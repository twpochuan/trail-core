import Std

namespace Trail

/-- A pointer published by one authority. Snapshot values are immutable. -/
structure Pointer (valueType : Type) where
  generation : Nat
  snapshot : valueType

/-- Compare the observed generation and publish the already validated snapshot. -/
def publish (current : Pointer valueType) (expected : Nat) (candidate : valueType) : Option (Pointer valueType) :=
  if current.generation = expected then some ⟨current.generation + 1, candidate⟩ else none

theorem stale_rejected (p : Pointer valueType) (expected : Nat) (candidate : valueType)
    (h : p.generation ≠ expected) : publish p expected candidate = none := by
  simp [publish, h]

theorem two_from_same_generation (p : Pointer valueType) (a b : valueType) :
    (publish p p.generation a).bind (fun updated => publish updated p.generation b) = none := by
  simp [publish]

/-- Equality of these labels stands for equality of the full wire identifiers. -/
structure Coordinate where
  objectKey : Nat × Nat
  digest : Nat
  deriving DecidableEq

abbrev Ref := Pointer (Option Coordinate)
abbrev RequestId := Nat × Nat  -- (caller, request_id) across all keys of one authority

structure Intent where
  key : Nat
  expected : Nat
  target : Option Coordinate
  deriving DecidableEq

structure Authority where
  refs : Nat → Ref
  receipts : RequestId → Option (Intent × Ref)

inductive Reply where
  | ok (receipt : Ref)
  | requestConflict | stale | missing | exhausted

def maxGeneration : Nat := 9007199254740991

/-- One atomic step on a well-formed request. The caller supplies exact target availability. -/
def cas (s : Authority) (available : Coordinate → Bool) (id : RequestId) (r : Intent) :
    Authority × Reply :=
  match s.receipts id with
  | some (old, receipt) => (s, if old = r then .ok receipt else .requestConflict)
  | none =>
    match publish (s.refs r.key) r.expected r.target with
    | none => (s, .stale)
    | some next =>
      if !r.target.all available then (s, .missing)
      else if next.generation ≤ maxGeneration then
        (⟨fun k => if k = r.key then next else s.refs k,
          fun i => if i = id then some (r, next) else s.receipts i⟩, .ok next)
      else (s, .exhausted)

theorem replay_preserves_authority (s : Authority) (available : Coordinate → Bool)
    (id : RequestId) (r : Intent) (past : Ref) (known : s.receipts id = some (r, past)) :
    cas s available id r = (s, .ok past) := by
  simp [cas, known]

theorem changed_intent_rejected (s : Authority) (available : Coordinate → Bool)
    (id : RequestId) (old new : Intent) (past : Ref)
    (known : s.receipts id = some (old, past)) (changed : old ≠ new) :
    cas s available id new = (s, .requestConflict) := by
  simp [cas, known, changed]

theorem clear_reclaim_and_replay (s : Authority) (available : Coordinate → Bool)
    (k g : Nat) (old next : Coordinate) (b c : RequestId)
    (current : s.refs k = ⟨g, some old⟩) (present : available next = true)
    (freshB : s.receipts b = none) (freshC : s.receipts c = none) (distinct : b ≠ c)
    (room : g + 2 ≤ maxGeneration) :
    let clear : Intent := ⟨k, g, none⟩
    let first := cas s available b clear
    let second := cas first.1 available c ⟨k, g + 1, some next⟩
    first.2 = .ok ⟨g + 1, none⟩ ∧ second.2 = .ok ⟨g + 2, some next⟩ ∧
    second.1.refs k = ⟨g + 2, some next⟩ ∧
    cas second.1 available b clear = (second.1, .ok ⟨g + 1, none⟩) := by
  have one : g + 1 ≤ maxGeneration := by omega
  simp [cas, publish, current, freshB, freshC, distinct, Ne.symm distinct, present, one, room]

/-- A record includes a label for the complete canonical body and its decoded links. -/
structure Record where
  coord : Coordinate
  body : Nat
  parents : List Coordinate
  pins : List Coordinate

abbrev History := Record → Prop

/-- A nonempty chain of parent links from an ancestor to a descendant. -/
inductive StrictAncestor (h : History) : Coordinate → Coordinate → Prop
  | direct {r p} (stored : h r) (edge : p ∈ r.parents) : StrictAncestor h p r.coord
  | via {r p q} (stored : h r) (edge : p ∈ r.parents) (rest : StrictAncestor h r.coord q) :
      StrictAncestor h p q

theorem heads_form_antichain (h : History) (candidates : List Coordinate)
    (heads : ∀ r, h r → ∀ p ∈ candidates, p ∉ r.parents) :
    ∀ a ∈ candidates, ∀ b ∈ candidates, ¬ StrictAncestor h a b := by
  intro a chosen b _ path
  cases path with
  | direct stored edge => exact heads _ stored _ chosen edge
  | via stored edge _ => exact heads _ stored _ chosen edge

def combine (a b : History) : History := fun r => a r ∨ b r

def ParentsAvailable (batch visible : History) : Prop :=
  ∀ r, batch r → ∀ p ∈ r.parents, ∃ parent, visible parent ∧ parent.coord = p

/-- Readers agree on an entire record for a digest, and on one creation per object. -/
def Compatible (a b : History) : Prop :=
  ∀ x y, a x → b y →
    (x.coord.digest = y.coord.digest ∨
      (x.coord.objectKey = y.coord.objectKey ∧ x.parents = [] ∧ y.parents = [])) → x = y

theorem compatible_union (a b : History)
    (ha : ParentsAvailable a a) (hb : ParentsAvailable b (combine a b))
    (aa : Compatible a a) (bb : Compatible b b) (ab : Compatible a b) :
    ParentsAvailable (combine a b) (combine a b) ∧ Compatible (combine a b) (combine a b) := by
  constructor
  · intro r member p parent
    rcases member with left | right
    · obtain ⟨x, hx, eq⟩ := ha r left p parent
      exact ⟨x, .inl hx, eq⟩
    · exact hb r right p parent
  · intro x y hx hy same
    rcases hx with ax | bx <;> rcases hy with ay | by'
    · exact aa x y ax ay same
    · exact ab x y ax by' same
    · apply (ab y x ay bx ?_).symm
      exact same.imp Eq.symm (fun ⟨h, l, r⟩ => ⟨h.symm, r, l⟩)
    · exact bb x y bx by' same

theorem exchange_order_and_retry (a b c : History) :
    combine (combine (combine a b) c) b = combine (combine a c) b := by
  funext r
  apply propext
  simp only [combine]
  grind

/-- Later evidence cannot retarget a retained revision. The destination may be absent. -/
theorem exact_pins_preserved (a b : History) (aa : Compatible a a) (ab : Compatible a b)
    (x : Record) (stored : a x) (p : Coordinate) :
    (∃ y, combine a b y ∧ y.coord = x.coord ∧ p ∈ y.pins) ↔ p ∈ x.pins := by
  constructor
  · rintro ⟨y, member, same, pin⟩
    have digest := congrArg Coordinate.digest same.symm
    have eq : x = y := member.elim (fun h => aa x y stored h (.inl digest))
      (fun h => ab x y stored h (.inl digest))
    exact eq.symm ▸ pin
  · exact fun pin => ⟨x, .inl stored, rfl, pin⟩

abbrev Parents (nodeType : Type) := nodeType → Option nodeType

/-- A nonempty path following child-to-parent edges. -/
inductive Path (parents : Parents nodeType) : nodeType → nodeType → Prop
  | one {a b} (h : parents a = some b) : Path parents a b
  | cons {a b c} (h : parents a = some b) (rest : Path parents b c) : Path parents a c

def Acyclic (parents : Parents nodeType) : Prop := ∀ n, ¬ Path parents n n

/-- One sufficient check for a finite forest is a natural-number rank strictly
    decreasing along every parent edge. No global root or tree policy is needed in CAS. -/
theorem ranked_acyclic (parents : Parents nodeType) (rank : nodeType → Nat)
    (decreases : ∀ a b, parents a = some b → rank b < rank a) : Acyclic parents := by
  have down : ∀ {a b}, Path parents a b → rank b < rank a := by
    intro a b path
    induction path with
    | one h => exact decreases _ _ h
    | cons h _ ih => exact Nat.lt_trans ih (decreases _ _ h)
  intro n path
  exact (Nat.lt_irrefl _) (down path)

/-- The accepted branch uses precisely the validated candidate; the losing branch
    leaves the current pointer in place. The caller supplies the validity of both. -/
theorem published_or_unchanged_is_acyclic
    (p : Pointer (Parents nodeType)) (expected : Nat) (candidate : Parents nodeType)
    (before : Acyclic p.snapshot) (validated : Acyclic candidate) :
    Acyclic ((publish p expected candidate).getD p).snapshot := by
  by_cases same : p.generation = expected <;> simp [publish, same, before, validated]

def leftOnly : Parents Bool
  | false => some true
  | true => none

def rightOnly : Parents Bool
  | false => none
  | true => some false

def bothEdges : Parents Bool
  | false => some true
  | true => some false

theorem left_only_safe : Acyclic leftOnly := by
  apply ranked_acyclic _ (fun b => if b then 0 else 1)
  intro a b h
  cases a <;> cases b <;> simp_all [leftOnly]

theorem right_only_safe : Acyclic rightOnly := by
  apply ranked_acyclic _ (fun b => if b then 1 else 0)
  intro a b h
  cases a <;> cases b <;> simp_all [rightOnly]

theorem independent_publications_can_cycle :
    Acyclic leftOnly ∧ Acyclic rightOnly ∧ ¬ Acyclic bothEdges := by
  refine ⟨left_only_safe, right_only_safe, ?_⟩
  intro safe
  exact safe false (.cons (b := true) rfl (.one rfl))

#print axioms Trail.two_from_same_generation
#print axioms Trail.published_or_unchanged_is_acyclic
#print axioms Trail.independent_publications_can_cycle

end Trail
