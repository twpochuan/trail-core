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
