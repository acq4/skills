# Architecture lens

Judge whether the change puts responsibilities in the right place; assume it works. Read how the changed code is called and what it calls. Look for responsibilities in the wrong place, code that reaches around an interface or into another part's internals, coupling between parts that were independent, and synchronization or other machinery the change adds or has to work around. For each, say what it makes harder to change, and for whom.
