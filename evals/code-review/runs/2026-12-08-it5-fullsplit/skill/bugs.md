# Bugs lens

Decide whether the change does what it sets out to do, in every situation it will meet. Read the code around each changed hunk and trace how the changed code is called and what it calls. Look for wrong logic or conditions, unhandled edge cases and missing inputs, fallbacks that quietly substitute a default, broken control flow, unsafe sharing between threads or processes, and errors that are swallowed or leave state half-updated. For each, describe the situation that triggers it and what goes wrong.
