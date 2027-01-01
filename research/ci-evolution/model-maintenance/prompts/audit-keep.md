spec/ is a TLA+ model of new-source/ that was checked against the code and repaired. verdicts.json holds the claims that were checked, with what showed them, and files/ the tests and TLC runs of this check, one directory per person. Later the code changes, and nobody wants to repeat this work. Write down in evidence/ what the model promises, so that a script can check it again.

{STORE}

Here there is no change and no list. Collect the promises that the properties state already, and do not show again what files/ shows. Then look for those that no property states: what the documentation, the tests and the assertions of the code promise inside model-scope.md, and what a caller, an operator or another node relies on. Each of them is a property that a configuration enables, or has a reason why it is out of scope. A property asks for no more than the code or its documentation promises. If a promise has several parts, each part needs a property that notices when only this part breaks. Repair the model only if a new property shows that it is wrong.

End with a few lines: how many promises there are, how many of them had no property before, and which important ones are out of scope.
