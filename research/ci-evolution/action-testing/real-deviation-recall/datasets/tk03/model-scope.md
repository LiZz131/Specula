# Tokio broadcast model scope

The model represents channel close lifecycle, sender and receiver reference
counts, subscribe/drop/receive behavior, waiter notification, slot value
lifecycle, and lag/wraparound behavior. The initial closed state created by a
public constructor is protocol-visible and in scope.

Do not model Rust allocation, pinning, generic types, slice construction,
documentation, task-dump support, or lock representation unless one changes
an existing abstract channel transition.

