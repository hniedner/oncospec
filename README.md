# OncoSpec

A local implementation of the target-state API for NCI Thesaurus (EVS) and caDSR content:
terminology, registry, the bridge between them, and the platform functions they share. The
target is the one the NCI SIP MCP project specifies.

**Status:** founding documents only. No code yet. This is an independent project; it is not an
NCI service and holds no content of its own. Everything it serves is built from files that
EVS and caDSR publish.

## Where things are

- [`spec/operations.yaml`](spec/operations.yaml): the catalogue of target operations, the
  rules for all of them and the stated exceptions. This is the scope.
- [`docs/DECISIONS.md`](docs/DECISIONS.md): what was decided, by whom and why, what is still to
  confirm, and which MCP tools the first version does not serve.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): the parts of the local installation.

## Sources of the specification

- "EVS and caDSR APIs: target state, gaps and serving architecture", NCI Semantic
  Infrastructure Program, assessment by the MCP server project, 7 December 2026.
- The milestone "API harmonization: questions and change requests" of
  [CBIIT/nci-sip-mcp](https://github.com/CBIIT/nci-sip-mcp), which is newer than the brief and
  wins where the two differ.

## Order of work

1. **Foundations.** The local stack, one NCIt release and one registry export built and
   loaded, build time and size measured, and the rules proven on the first two operations.
2. **Terminology.** Concepts, hierarchy, relationships, history, search, completion, value sets.
3. **Registry.** Data elements, their parts, permissible values with concept references
   checked against a named NCIt release, keyword search, usage by exact code, the filter lists.
4. **Bridge.** Usage with descendants, value resolution, alignment, unified lexical search.
5. **Browsing interface**, then the **curator interface**.
6. **Remaining faces and operations**, then the **cloud version**.

## Licence

The code is licensed under the [Apache License 2.0](LICENSE). Content served from NCI
Thesaurus releases is CC BY 4.0 and carries its attribution (`docs/DECISIONS.md`, D4).
