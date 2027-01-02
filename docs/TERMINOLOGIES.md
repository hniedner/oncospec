# Other terminologies: a design note

Written on 27 December 2026 for D32, whose three recommendations the owner agreed to. Nothing of it is built. It says
how OncoSpec could later serve the terminologies that NCIt maps to, and what must not stand in their way until then.

## What NCIt maps to

Counted in NCIt 26.11e, property `Maps_To` (P375): 16,125 concepts, 31,807 rows. Licences were read on the publishers'
pages on 27 December 2026; this is no legal advice.

| Target | Concepts | Its codes | Rows | Licence as read |
| --- | ---: | ---: | ---: | --- |
| GDC (names of its data fields) | 10,302 | 364 | 16,896 | free by [NCI's general statement](https://www.cancer.gov/policies/copyright-reuse); nothing found for GDC itself |
| MedDRA | 6,022 | 1,975 | 9,686 | [a subscription is needed](https://admin.ich.org/sites/default/files/2026-07/meddra_factsheet1_accessing_meddra-7July2026.pdf) |
| ICD-O-3 | 1,760 | 1,545 | 3,694 | unknown: WHO's page could not be opened |
| ICD-10-CM 2017 | 378 | 799 | 806 | unknown: no statement on [its page](https://www.cdc.gov/nchs/icd/icd-10-cm/index.html) |
| ICD-9-CM 2014 | 368 | 709 | 715 | unknown: no statement read |
| ICD-10 2016 | 10 | 10 | 10 | [WHO's permission is needed](https://cdn.who.int/media/docs/default-source/publishing-policies/copyright/who-faq-licensing-icd-10.pdf?sfvrsn=b2c8a69a_0) |

NCIt also carries single codes of others as properties or beside its synonyms:
- **Free, or free with attribution:** HGNC (6,557 concepts), Swiss-Prot (6,523), ChEBI (3,503), NCBI Taxonomy (2,227).
- **A licence or registration needed:** UMLS (122,852 concepts), SNOMED CT (458 codes), KEGG (239 concepts; free for
  academic use of its website).
- **Unknown:** OMIM, UNII, CAS numbers, LOINC, the NCI Metathesaurus.
- **The Gene Ontology** (CC BY 4.0) is no target of `Maps_To`. NCIt names its terms on 1,320 concepts (`GO_Annotation`),
  and NCI publishes a small mapping file, `GO-NCIt_Mapping.txt`, beside the release.

NCIt's own licence is CC BY 4.0. [Its terms](https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ThesaurusTermsofUse.htm) say
nothing about the codes of others inside the file.

## What comes first

The owner decided on 1 January 2027 (D47): the codes that the NCIt release itself holds, and of these GDC and ICD-O-3 in
version 3.2. MedDRA waits. Counted in NCIt 26.09d, property `Maps_To`:

| Target | Rows | Concepts | Relation as NCIt states it |
| --- | ---: | ---: | --- |
| GDC | 16,896 | 10,302 | Has Synonym 13,494, Related To 3,402 |
| ICD-O-3, 3.2 | 1,882 | 1,682 | Related To 1,881, Has Synonym 1 |
| ICD-O-3, 3.1 (not used) | 1,812 | 1,609 | Related To 1,811, Has Synonym 1 |

77 concepts have an entry of 3.1 and none of 3.2. Each answer and page says which version it uses and that the release
holds the other one too.

## The design

1. **Mappings are records of their own:** source and target, each with terminology, release and code; the kind (synonym,
   broader, narrower, related); and who states it. They are served also when the target is not loaded, and then
   say so. The target's name is what the source file gives, or read from the loaded target at the request, never copied.
2. **One loader for each terminology, behind one interface.** A loader reads published files and writes a content state;
   it alone knows the rules of its terminology: the form of codes, which edges build the hierarchy, what makes a concept
   inactive. The rest of the service takes a code as a text.
3. **Licence and attribution belong to the content state,** and every answer names them.
4. **Licensed terminologies are an option, off by default.** An adopter loads them from files of its own, under its own
   licence. Nothing of them is in the repository, an image, a fixture, a log or a public demo.
5. **Who may see them:** at first an installation with licensed content is closed as a whole, in front of the service,
   and its answers are not kept in shared caches. Access for each terminology within one installation can be added
   later. Search, counts, completion, graph, export, caches and logs must then show nothing to a user without the
   right, tested with two users.
6. **One search index for each content state.** A search across terminologies asks each index the user may see and joins
   the lists. A shared index would let licensed content into the totals, the order and the completion of others. Its
   cost has to be measured against the speed goal (D24), and the order of a joined list is open, since the ranks of two
   indexes cannot be compared as they are.

## What must hold from now on

A check of the code and of the first pages (27 December) found the stored layout and the published addresses ready for
a second terminology: `{terminology}@{version}` in every address, one schema for each state, codes stored as text. To
write down before the first release (#129, #130):
- **In the contract:** value lists and the order of codes are those of the terminology named in `state`; another one may
  add values, and orders its codes its own way.
- **For the search package:** one build for each content state, and ties ordered by the code as text, not as a number.

To change with the second loader, and not before: the pattern for codes, the sorting by a code's number, the licence
that is written into the service and the page, and paths for codes with a slash, such as `8000/3`. A terminology
without a hierarchy makes every concept a top concept, and the service keeps that list in memory and walks it.

## Order

1. The mappings that NCIt itself holds (A10), without loading a target.
2. After the first version: ICD-O-3.2 and ICD-O-4 as terminologies of their own, from the publisher's files and once
   its terms are read (D50).
3. An option for licensed ones, when an adopter asks for it.
