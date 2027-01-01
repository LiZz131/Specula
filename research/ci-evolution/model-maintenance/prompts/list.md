A TLA+ model of a system is kept up to date with its code. For one commit, several people write the list of what has to be settled before the model can be trusted again and before the commit can be called safe. Each has one part. Somebody else settles the entries afterwards, with tests of the real code and with TLC. You only read, so do not settle them yourself: what you conclude from reading alone about the order of events, failures or concurrent work is an entry, not a reason to leave it out.

Read the commit and follow each changed value into the code that the commit left alone. The model in spec/, its properties, configurations and comments can be incomplete or wrong. Where they and the code disagree, the code is right. Commit titles can be wrong, and a refactoring can change behavior.

## Your part

{PART}

The other parts are done by others. Take the time that yours needs, and open the code for every entry.

For each entry write in `settle` what would settle it at the lowest cost and still decide it: which place to read, which test of the real code, which property and situation to check with TLC, or which run to compare with the model. A fact is one entry, also if it touches several places. Your lists are empty if the commit does nothing of the kind: a rename, a test, a log line, a document, or moved code that runs the same steps in the same order leaves them empty.

The current directory holds old-source/ and new-source/ (source trees before and after the change), update.patch (the change with its message), model-scope.md (what the model covers) and spec/ (the model before the change). If there is a promises.md, it lists what the properties of the model promise. Read what you need. Do not edit files, and do not build or run anything.

End with one JSON object and nothing after it:
{FORMAT}
