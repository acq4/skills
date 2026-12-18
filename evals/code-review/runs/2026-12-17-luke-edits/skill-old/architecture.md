# Architecture lens

Judge whether the change puts responsibilities in the right place; assume it works. Read how the changed code is called and what it calls. Look for responsibilities in the wrong place, code that reaches around an interface or into another part's internals, coupling between parts that were independent, and synchronization or other machinery the change adds or has to work around. For each, say what it makes harder to change, and for whom.

For each concern the change handles that the rest of the project also handles (error reporting, logging, configuration, threading, persistence, user interaction), find how the project already does it. A second mechanism for the same job is a finding even when it works. Especially say what the project's usual path gives that the new one loses.
