use super::*;

// Node numbers are topological. Neither reachability nor expected heads use SQL.
const PARENTS: [&[usize]; 12] = [
    &[],
    &[0],
    &[0],
    &[0],
    &[1, 2],
    &[1],
    &[3],
    &[4, 6],
    &[5, 6],
    &[7],
    &[7],
    &[8, 9],
];

fn ids<'a>(records: &'a [Value], nodes: &[usize]) -> Vec<&'a str> {
    nodes
        .iter()
        .map(|&i| records[i]["revision_id"].as_str().unwrap())
        .collect()
}

fn history() -> Vec<Value> {
    let mut records = Vec::new();
    for (i, parents) in PARENTS.iter().enumerate() {
        let raw = body(
            OBJECT,
            "brief/source",
            &format!("Node {i}"),
            &ids(&records, parents),
        );
        let event = trail_model::decode_event(&raw).unwrap();
        records.push(
            json!({"revision_id":event.revision_id,"body":trail_model::parse_json(&raw).unwrap()}),
        );
    }
    records
}

fn packet(records: &[Value]) -> Value {
    json!({"format":"trail-core/packet/1", "events":records})
}

fn state(db: &Store) -> (Value, Value) {
    (
        db.export_packet().unwrap(),
        db.heads(ORIGIN, OBJECT).unwrap(),
    )
}

fn expected(records: &[Value]) -> (Value, Value) {
    let mut sorted = records.to_vec();
    sorted.sort_by(|a, b| a["revision_id"].as_str().cmp(&b["revision_id"].as_str()));
    let mut heads = ids(records, &[10, 11]);
    heads.sort_unstable();
    let heads: Vec<_> = heads
        .iter()
        .map(|id| json!({"origin_store_id":ORIGIN, "object_ulid":OBJECT, "revision_id":id}))
        .collect();
    (packet(&sorted), json!(heads))
}

#[test]
fn every_pair_and_triple_agrees_with_reachability() {
    let records = history();
    let mut ancestors = [0u16; PARENTS.len()];
    for (node, parents) in PARENTS.iter().enumerate() {
        for &p in *parents {
            ancestors[node] |= ancestors[p] | (1 << p);
        }
    }
    let input = serde_json::to_vec(&packet(&records)).unwrap();
    let original = expected(&records);
    let (mut allowed, mut refused) = (0, 0);
    for mask in 0u16..(1 << PARENTS.len()) {
        if !matches!(mask.count_ones(), 2 | 3) {
            continue;
        }
        // Start every case from the same graph, including its two current heads.
        let mut db = store();
        db.import_packet(&input).unwrap();
        let nodes: Vec<_> = (0..PARENTS.len())
            .filter(|i| mask & (1 << i) != 0)
            .collect();
        let related = nodes.iter().any(|&i| ancestors[i] & mask != 0);
        let raw = body(OBJECT, "brief/source", "Merge", &ids(&records, &nodes));
        let result = db.ingest(&raw);
        if related {
            assert_eq!(
                result.as_ref().err().map(StoreError::code),
                Some("related_merge_parents"),
                "{nodes:?}"
            );
            assert_eq!(state(&db), original, "{nodes:?}");
            refused += 1;
        } else {
            let key = result.unwrap_or_else(|err| panic!("{nodes:?}: {err}"));
            assert_eq!(
                key.revision_id,
                trail_model::decode_event(&raw).unwrap().revision_id,
                "{nodes:?}"
            );
            assert!(db.contains(&key).unwrap(), "{nodes:?}");
            allowed += 1;
        }
    }
    assert_eq!((allowed, refused), (29, 257));
}

#[test]
fn seeded_batches_preserve_history_and_heads() {
    let records = history();
    let original = expected(&records);
    for seed in [0x084, 0x249, 0x52a] {
        // Each set bit ends a batch after that node. Send each batch in reverse order.
        eprintln!("Replay seed {seed:#x} with cargo test -p trail-store seeded_batches");
        let mut db = store();
        let mut start = 0;
        for end in 0..records.len() {
            if seed & (1 << end) != 0 || end + 1 == records.len() {
                let mut batch = records[start..=end].to_vec();
                batch.reverse();
                let raw = packet(&batch).to_string();
                for count in [batch.len(), 0] {
                    assert_eq!(
                        db.import_packet(raw.as_bytes())
                            .unwrap_or_else(|e| panic!("{e}: {raw}")),
                        count,
                        "seed {seed:#x}, batch {start}..={end}"
                    );
                }
                start = end + 1;
            }
        }
        assert_eq!(state(&db), original);
        db.rebuild_indexes().unwrap();
        assert_eq!(state(&db), original);
        let dir = std::env::temp_dir().join(format!("trail-merge-{}", db.store_id()));
        std::fs::create_dir(&dir).unwrap();
        let backup = dir.join("backup");
        let restored = dir.join("restored");
        db.backup(&backup).unwrap();
        Store::copy_verified(&backup, &restored).unwrap();
        assert_eq!(state(&Store::open(&restored).unwrap()), original);
        std::fs::remove_dir_all(dir).unwrap();
    }
}
