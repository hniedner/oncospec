# Reading the answers

What a caller has to know to read an answer rightly, beside the contract (`/openapi.json`).

## Searches by words that you can repeat

`match` says what a concept needs to be found (operation A8, `GET /terminology/ncit@26.09d/concepts:search`):

- **`any`:** at least one of the words, in any of its names.
- **`all`:** every word, in one and the same name, in whatever order.

With both, a word is a run of letters and digits. Case and accents do not count, every other sign separates words, and a
word is compared whole, as the release spells it. A phrase is no match type of its own: a name equal to the text comes
first.

The examples are of NCIt 26.09d, which needs no licence. Codes stand for concepts: C4835 Bone Ewing Sarcoma, C6621
Metastatic Bone Ewing Sarcoma, C172634 Skin Ewing Sarcoma (a synonym is "Cutaneous Ewing Sarcoma"), C3263 Neoplasm by
Site, C9292 Solid Neoplasm (a synonym is "Solid Tumour"), C99211 EWSR1/ERG Fusion Gene, C12578 Epithelial Cell, C36779
Malignant Epithelial Cell.

| Text | `match` | Concepts | First | Also found | Not found | What it shows |
| --- | --- | ---: | --- | --- | --- | --- |
| `bone ewing sarcoma` | `all` | 5 | C4835 | C6621 | C172634 | all words in one name; the name equal to the text first |
| `sarcoma ewing bone` | `all` | 5 | C4835 | C6621 | C172634 | the order of the words does not matter |
| `bone ewing sarcoma` | `any` | 2296 | C4835 | C6621, C172634 | C12578 | one of the words is enough |
| `CUTANEOUS ewing sarcoma` | `all` | 1 | C172634 | | C4835 | a synonym finds the concept; case does not count |
| `solid tumour` | `all` | 1 | C9292 | | C3263 | the spelling of a synonym |
| `EWSR1/ERG` | `all` | 3 | C99211 | | C4835 | a sign separates two words |
| `epithelial cell` | `all` | 161 | C12578 | C36779 | C3263 | |
| `epithelial cells` | `all` | 32 | C12578 | | C36779 | the plural is another word |

`uv run python -m scripts.search_examples --base-url URL` asks a running service all of them and compares; a test holds
them on the excerpt of the release in this repository.

## Labels of the concepts in the registry

caDSR labels the concepts of its items in two ways, and OncoSpec serves both as the export writes them: `system` names the
terminology a code comes from (the export's `ORIGIN`), `source` the kind of code (its `EVS_SOURCE`). Which of them point
to NCI Thesaurus is this project's rule (D36, D52): `system` is NCI Thesaurus or CTCAE, and the code is a single NCIt
code, `C` and digits. `source` does not decide. A combined code such as `C45255::+120` is no reference.

| `source` as written | What it means | Read as an NCIt reference |
| --- | --- | --- |
| `NCI_CONCEPT_CODE` | the code is a concept code of NCI Thesaurus | by that rule |
| `CTCAE_CODE` | a term of CTCAE, which NCI Thesaurus holds; some codes are NCIt's, others CTCAE's own, such as `E10002` | as above, where the code is NCIt's |
| `RADLEX_CODE` | a term of the radiology terminology RadLex; with the system NCI Thesaurus the code is NCIt's | as above |
| `UMLS_CUI` | a concept identifier of the Unified Medical Language System, such as `C0012634` | in two uses only, whose `system` is NCI Thesaurus |
| `NCI_META_CUI` | a concept identifier of the NCI Metathesaurus | no |
| `LOINC_CODE` | a code of LOINC, for laboratory tests and observations | no |
| `MEDDRA_CODE` | a code of MedDRA, for adverse events | no |
| `SNOMED-CT_CODE` | a code of SNOMED CT | no |
| `NCI_MO_CODE` | a code of the MGED Ontology, for microarray experiments | no |
| `VA_NDF_CODE` | a code of the National Drug File of the US Department of Veterans Affairs | no |
| `GO_CODE` | a code of the Gene Ontology | no |

The meanings are this project's reading of the labels; the export does not explain them. A code without a `system` is
served without one and is no reference; one without a `source` can be. `check` at a reference says what the named
release holds of the code.
