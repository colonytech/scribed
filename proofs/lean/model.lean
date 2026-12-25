import cavity_core

namespace scribed.editorial_policy

open leanonme.cavity_core

/-- identities and bytes of an observed field or term. -/
structure located_text where
  line : Nat
  field : Nat
  start : Nat
  text : String
  deriving DecidableEq

/-- exceptions come only from verified proper names and source code spelling. -/
inductive casing_exception_kind where
  | proper_name
  | code_item

structure casing_exception where
  kind : casing_exception_kind
  span : located_text

/-- classified title evidence carries the complete verified field location and text. -/
structure verified_title where
  whole_field : located_text

def exact_match (observed : located_text) (expected : Option located_text) : Bool :=
  match expected with
  | none => false
  | some span => decide (observed = span)

def colon_finding (observed : located_text) (title : Option verified_title)
    (generic_colon_lead : Bool) : Bool :=
  generic_colon_lead && !(exact_match observed (title.map verified_title.whole_field))

def frame_finding (observed : located_text) (title : Option verified_title)
    (generic_colon_lead phrase_frame : Bool) : Bool :=
  colon_finding observed title generic_colon_lead || phrase_frame

/-- only terms identified by the owner protocol and function registry enter this rule. -/
def casing_finding (observed : located_text) (canonical : Option String)
    (exception : Option casing_exception) : Bool :=
  match canonical with
  | none => false
  | some lower => decide (observed.text ≠ lower) &&
      !(exact_match observed (exception.map casing_exception.span))

theorem exact_match_iff (observed : located_text) (expected : Option located_text) :
    exact_match observed expected = true ↔ expected = some observed := by
  cases expected <;> simp [exact_match, eq_comm]

theorem verified_title_preserves_phrase_frame (observed : located_text)
    (generic_colon_lead phrase_frame : Bool) :
    frame_finding observed (some ⟨observed⟩) generic_colon_lead phrase_frame = phrase_frame := by
  simp [frame_finding, colon_finding, exact_match]

theorem frame_without_verified_title (observed : located_text) (title : Option verified_title)
    (generic_colon_lead phrase_frame : Bool)
    (h : title.map verified_title.whole_field ≠ some observed) :
    frame_finding observed title generic_colon_lead phrase_frame =
      (generic_colon_lead || phrase_frame) := by
  have h_match : exact_match observed (title.map verified_title.whole_field) = false := by
    cases h_found : exact_match observed (title.map verified_title.whole_field)
    · rfl
    · exact False.elim (h ((exact_match_iff _ _).mp h_found))
  simp [frame_finding, colon_finding, h_match]

theorem ordinary_name_is_unrestricted (observed : located_text)
    (exception : Option casing_exception) :
    casing_finding observed none exception = false := rfl

theorem approved_case_is_preserved (observed : located_text)
    (canonical : Option String) (kind : casing_exception_kind) :
    casing_finding observed canonical (some ⟨kind, observed⟩) = false := by
  cases canonical <;> simp [casing_finding, exact_match]

theorem unprotected_case_is_enforced (observed : located_text) (canonical : String)
    (exception : Option casing_exception)
    (h : exception.map casing_exception.span ≠ some observed) :
    casing_finding observed (some canonical) exception = decide (observed.text ≠ canonical) := by
  have h_match : exact_match observed (exception.map casing_exception.span) = false := by
    cases h_found : exact_match observed (exception.map casing_exception.span)
    · rfl
    · exact False.elim (h ((exact_match_iff _ _).mp h_found))
  simp [casing_finding, h_match]

/-- editorial classification observes a cavity through the unchanged shared state. -/
def observation_step : cavity_transition where
  fwd := id
  rev := id
  h_left_inv := fun _ => rfl
  h_right_inv := fun _ => rfl
  h_preserves_confinement := fun _ confined => confined

structure editorial_findings where
  frame : Bool
  casing : Bool
  other : Nat → Bool

def observe (state : unified_cavity) (observed : located_text)
    (title : Option verified_title) (canonical : Option String)
    (exception : Option casing_exception) (generic_colon_lead phrase_frame : Bool)
    (other : Nat → Bool) : unified_cavity × editorial_findings :=
  (observation_step.fwd state,
    ⟨frame_finding observed title generic_colon_lead phrase_frame,
      casing_finding observed canonical exception, other⟩)

theorem observation_preserves_state (state : unified_cavity) (observed : located_text)
    (title : Option verified_title) (canonical : Option String)
    (exception : Option casing_exception) (generic_colon_lead phrase_frame : Bool)
    (other : Nat → Bool) :
    (observe state observed title canonical exception generic_colon_lead phrase_frame other).1 =
      state := rfl

theorem observation_preserves_other_findings (state : unified_cavity) (observed : located_text)
    (title : Option verified_title) (canonical : Option String)
    (exception : Option casing_exception) (generic_colon_lead phrase_frame : Bool)
    (other : Nat → Bool) (index : Nat) :
    (observe state observed title canonical exception generic_colon_lead phrase_frame other).2.other
      index = other index := rfl

#print axioms exact_match_iff
#print axioms verified_title_preserves_phrase_frame
#print axioms frame_without_verified_title
#print axioms ordinary_name_is_unrestricted
#print axioms approved_case_is_preserved
#print axioms unprotected_case_is_enforced
#print axioms observation_step
#print axioms observation_preserves_state
#print axioms observation_preserves_other_findings

end scribed.editorial_policy
