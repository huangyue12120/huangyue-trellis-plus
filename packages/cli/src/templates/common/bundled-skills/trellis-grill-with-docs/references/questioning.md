# Questioning Method

This reference adapts Matt Pocock's `grilling` method. It supplies the questioning technique; Trellis still owns the phase transition and approval boundary.

## Dependency Frontier

Ask about the earliest unresolved choice that constrains the largest number of later choices. Work from:

1. outcome and user-visible acceptance;
2. scope and exclusions;
3. compatibility, data, and operational constraints;
4. design and implementation choices;
5. verification and delivery evidence.

Do not ask a downstream implementation question while an upstream product or acceptance decision would invalidate it.

## One Question Per Turn

For each turn:

1. state what decision is blocked;
2. give the smallest useful set of options when options are known;
3. recommend an option and explain the concrete reason;
4. identify the consequence of choosing differently;
5. ask one question and wait for the user's answer.

If repository evidence resolves the question, record the evidence instead of asking the user to repeat it. If no option is safe to recommend, ask a neutral question and mark the uncertainty.

## Optional Reframe And Sharpen

Use these methods only when they resolve a real decision gap and the user has
not declined them. They are techniques within this entry, not new skills,
mandatory rounds, or a fixed questionnaire.

- **Reframe** when the request is anchored to a proposed solution but the
  outcome is unclear. Restate the desired user outcome, distinguish facts from
  assumptions, and offer the smallest relevant alternative. Do not silently
  replace the user's goal. A change to scope, compatibility, or accepted risk
  requires a fresh user decision before planning proceeds.
- **Sharpen** when the goal is understood but acceptance is vague. Turn it into
  an observable user path, a counterexample, and explicit exclusions. Keep the
  original wording beside the proposed interpretation until confirmed; a more
  precise recommendation is not user approval.

Resolve technical unknowns through repository evidence or an authorized
experiment. For an unresolved product preference, ask the single highest-value
question and stop. Skip either method once the gap is closed; do not continue
questioning to satisfy an invented round count.

## Stop Conditions

Stop questioning when the remaining choices are implementation details covered by project conventions or when the user explicitly defers a non-blocking choice. Record deferred choices as unresolved; do not silently select them.
