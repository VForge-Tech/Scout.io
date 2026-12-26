# 0005 SHA-256 lookup for API keys

**Decision.** Store `SHA-256(key)` in a unique, indexed column and look the key
up directly. Reject inactive and expired keys. Accept keys through `X-API-Key`
as the documentation says. Keys act as the user who created them, but cannot
manage keys, second factor or billing.

**Why.** Keys are 256 random bits, so guessing is not feasible and a slow hash
adds nothing. bcrypt also prevents an indexed lookup, which made the cost grow
with the number of keys on the platform.

**Rejected.**
- Keyed hash (HMAC): protects a leaked table only against guessing, which is
  already infeasible, and ties every key to a secret that must then never rotate.
- Prefix index plus bcrypt: works, at about 200 ms of CPU for each request.

**Migration.** The raw keys are unknown, so old rows keep the bcrypt hash. When
one is used, candidates are narrowed by the stored 8-character prefix, checked
once, and the new hash is saved. The bcrypt path can be removed after the longest
key lifetime (one year by default).
