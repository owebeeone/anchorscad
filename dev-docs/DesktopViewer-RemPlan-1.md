# Basic viewer design remediation 1

The isolated baseline is `68efde6204be6c1059d5b5f711373f6ccc01cccd`.
Both reviews identified the same placement ambiguity. Apply one local
clarification to the adapter and acceptance criteria. No API changes.

- **Safety P2-1 — accept.** The adapter must refuse unsupported component
  placement before constructing the scene. A read-only in-memory probe
  with two tetrahedra and a translated duplicate of the first component
  showed that the installed reader returns the transform in
  `xdatatree_unused_xml_attributes`. Check this retained information.
  Require equivalent source validation if that evidence is unavailable.
  Retrace a translated duplicate and an ordinary supported assembly.
- **Consistency P3-1 — clarify in the same correction.** Use spatially
  separated same-label meshes with baked coordinates under one printable
  assembly. Retrace independent picks and hiding one copy. Separately
  test two placed instances of one mesh in a synthetic scene.

The gate is a design review. Check the specified test cases and links,
then obtain both reviewers' closure decisions on the same snapshot.
