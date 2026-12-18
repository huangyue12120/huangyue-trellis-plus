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

## Stop Conditions

Stop questioning when the remaining choices are implementation details covered by project conventions or when the user explicitly defers a non-blocking choice. Record deferred choices as unresolved; do not silently select them.
