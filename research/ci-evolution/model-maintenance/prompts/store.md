evidence/ says what the properties of the model promise. It has two parts, and both have to be true for new-source/ when you are done.

evidence/promises.json has one entry per promise:

{"promises": [{"id": "prm-1", "promise": "<what users or other code may rely on>", "source": "<documentation, test, commit or assertion that says so>", "property": "<name>", "configs": ["..."]}]}

Every promise is a property that a configuration enables. A promise that is left out has "out_of_scope": "<reason>" instead of a property. Go through all entries for this change: correct the ones that it makes wrong, remove the ones that it makes superfluous, and add what is new. Keep the ids of the others. promises.md shows the same list.

evidence/index.json holds what a script can check again without anybody reading it, as {"evidence": [...]} with one object per property:

- `id` (short and speaking), `claim` (one exact statement), `relied_on_by` (`users` or `code`), `operators` (of the model, can be empty)
- `kind: property`, TLC shows it: `module`, `config`, `property`, and `broken` [{"file", "old", "new"}], edits of spec/ that break the claim and make TLC report the property. For a bug that TLC shows, leave out `broken` and set `expect` to `violated`.

A script checks every property when you are done, and tells you what fails.
