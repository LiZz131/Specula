---
name: action-notes
description: Keep short notes above the actions of a TLA+ model that say which code each one models and which simplifications and assumptions it depends on. Use once to add the notes to an existing model, then on every code update to recheck and refresh them.
---

# Action notes

A model leaves things out and takes things for granted. Each choice was safe because of some fact in the code. An update can remove that fact in one place and break the choice in another, and the diff alone does not show it. The notes keep each choice and its reason beside the action, so the next update can find and recheck them.

## Format

Notes are comments in `base.tla`, directly above the operator they describe. The example is a seat booking service.

```tla
\* code: Bookings.find, Bookings.confirm
\* abstraction: an expired booking disappears at once.
\*   because:   every reader calls Bookings.purge before it looks at the table.
\*   relies on: Bookings.purge, Bookings.find, Bookings.list, Booking.expiresAt
\*   held by:   accident (each reader happens to purge first)
\*   if broken: the model never shows an expired booking being confirmed; NoExpiredSeat
\* assumption: a booking number is never used twice.
\*   because:   Numbers.next only counts up and lives as long as the table.
\*   relies on: Numbers.next, Bookings.clear
\*   held by:   nothing (confirm looks up the number and does not compare the customer)
\*   if broken: a late confirmation takes another customer's seat; ConfirmOwnSeat
Confirm(c, n) == ...
```

- `code`: what the operator models. Give names of functions, branches and types. Line numbers go stale after one update.
- `abstraction`: something the model leaves out, merges or makes atomic. `assumption`: something the code takes for granted without checking it here.
- `because`: the fact in the code that makes this safe today. If the model already differs from the code, write `does not hold:` and what the code does instead.
- `relies on`: every name whose change should cause a recheck. Include types, fields, constants and callers. A function that nobody edits can still break when it meets a new kind of value. Include the thing left out, so that a new use of it is found.
- `held by`: `design` if the code enforces or documents it, `accident` if it is only a by-product of how the code works today, `nothing` if no code ensures it.
- `if broken`: what goes wrong once the fact stops being true, and the property that concerns it if one exists.
- `open`: optional. A question that somebody still has to answer: a comparison that reading cannot settle, or something the last update broke that a property may depend on. A known difference between the model and the code is not a question. It belongs in `because`.

A note is there for the next update, so it has to earn a recheck. Write it only when a plausible change to this code would make `because` false and leave the model or a property wrong. If `because` or `if broken` would say "none", or the note only explains how the model is written, leave it out. An operator without such a choice gets only its `code` line. A small helper needs no line. Keep each field to one line where possible. Use only the labels above, and leave test counts, logs and the history of edits to the report.

Choices shared by several operators go at the top of `base.tla` under the header below. So does code left out of the model on purpose. List it by name, and give it a full note when the model would be wrong if something modeled started to use it.

```tla
\* Notes checked against <commit>. If a note and the code disagree, the code is right.
```

## First time

Use the model and the code at the revision it describes. Change comments only.

1. For each action that `Next` or `Init` reaches, and each helper that models a function of its own, find the code and write the `code` line.
2. Compare the operator with that code. Existing comments, the modeling brief and the analysis report often state a choice without its reason, or the reason in another file. Bring both here after checking them in the code.
3. Look for choices nobody wrote down. Which values does a branch or a scan pass over silently? Which order, uniqueness or earlier step does it count on? Which steps became one, and what could run between them? Which code was left out because nothing uses it today?
4. If the model is already wrong, leave it as it is and record the difference in a note whose `because` starts with `does not hold:`.
5. Reread the notes and delete those that would not earn a recheck.

## After an update

Before editing the model:

1. Take the names the diff adds, removes or changes, including anything that gains or loses a caller. Search `base.tla` for them and read every note that names one, plus any note with an `open` line.
2. Read the new code and decide for each note whether its `because` is still true.
3. Then go the other way, because the update can break unchanged code that has no note yet. For each call the update adds or redirects, open the implementation that now runs. For each value, kind or state it adds, clears or reorders, open every unchanged place that reads it. Ask what that code took for granted and whether it still gets it.

Then act on each note:

- **Holds.** Leave it.
- **An abstraction no longer holds.** Refine the model so it can show the difference.
- **An assumption no longer holds.** Model what the code does now. Do not add a guard that keeps the assumption true. Add a line `open: <what the update broke, with the code location>` for the property review.
- **Unsure.** Add an `open` line saying what is missing. This includes any claim that the new code computes the same result as the model by another route, such as incrementally or with a cache. Reading cannot settle that. Name the two computations and the inputs to compare, so that action testing can run them.

After editing the model, refresh the notes. Rewrite those whose reason changed, delete those whose choice is gone, add notes for new choices, correct the names in `code` and set the new commit in the header. The header names the commit only, not what the update did. If no input names it, write `<last known commit> plus later updates`. In the report, list the notes you rechecked and the unchanged code you opened in step 3. Give each one its result and the code that shows it.
