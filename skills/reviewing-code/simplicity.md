# Simplicity lens

Judge whether the change reaches its result as simply as it could, measured by how much a reader must keep in mind to follow it; assume it works. Read the surrounding code so you know what already exists. Look for abstractions, flags, options, indirection or defensive checks that the problem doesn't need; state that is stored when it could be derived, or recomputed when it never changes; and generality nothing uses, such as a parameter every caller passes the same value, a base class or mixin with one user, or a shared home for code only one place calls. Find the callers and values before calling something unused.

A well-named helper usually lowers that load, even with one caller; prefer moving code next to its user, or dropping a parameter that never varies, over inlining it. For each finding, describe the simpler version and what the reader would no longer need to keep in mind.
