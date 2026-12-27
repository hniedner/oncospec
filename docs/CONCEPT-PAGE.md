# The first web pages: design sheet

What the start page and the concept page of milestone M4, step 1, are held to (#112; decisions: D7, D20, D31). For
people who curate or look up NCIt concepts. Every figure from NCIt is from release 26.09d.

## Tasks

The pages are judged by these five. Each names a real case, what the user does, and when it is done. #119 has a fresh
tester walk them with only the page.

| # | Question | Case | What the user does | Done when they can say |
| --- | --- | --- | --- | --- |
| 1 | **What is this code, and is it still in use?** | A data file says C4817 | Types the code, reads | Ewing Sarcoma, NCI's definition of it, and that it is in use |
| 2 | **Where does it stand?** | C4817 again | Opens all paths; opens a parent in the graph to see what stands beside it | It has 2 parents and 4 paths to the top, and which concepts share a parent with it |
| 3 | **Which concept is the most exact?** | A record says "recurrent soft tissue sarcoma", the user starts at Sarcoma, C9118 | Filters its 27 children by "recurrent", opens the one found, filters again | C139002, Recurrent Soft Tissue Sarcoma |
| 4 | **What became of this old code?** | Older data say C6642 | Types the code, reads the notice, follows its link | It was merged into C6606, Mediastinal Sarcoma, on 2026-08-31, and C6606 is in use |
| 5 | **How do I get there without a code?** | The user wants malignant neoplasms | Walks down from the top concepts | C9305, after five choices: Disease, Disorder or Finding; Disease or Disorder; Neoplasm; Neoplasm by Special Category; Malignant Neoplasm |

Each task ends with a link that shows a colleague the same view of the same release. Each can be done by keyboard
alone, and without the graph. Task 4 also holds for a code that only the history file knows, such as C227507, merged into C191688.

Search by name is not in step 1 (D30). Task 5 is the way round it and no replacement.

## The two pages

**Start.** A field for a code, the top concepts with their numbers of children, the choice of the release. It says that
search by name comes later.

**Concept,** from top to bottom:
1. Name, code, whether it is in use or retired, semantic type. For a retired code a notice says when and into what.
2. The definition of NCI first, other sources' definitions folded. Synonyms. History, folded.
3. Where it stands: two paths, the others folded, with their number.
4. Parents and children: table and graph, linked, in one of five arrangements.
5. The API requests behind the page, folded.

Every page names its release, carries the licence with its attribution, and says that OncoSpec is no NCI service. What
the release lacks is said to be absent, never filled in.

**The graph** shows parents above and children below. Pointing and choosing go both ways between graph and table.
Opening a neighbour adds its own parents and children. What is opened is not in the address, and the page says so.

## Addresses

A page's address is the API's address of the same thing, without `/terminology`:

| Page | Address |
| --- | --- |
| Start | `/` |
| A concept | `/ncit@26.09d/concepts/C4817` |
| Later, a data element | `/cadsr@2026-07-01/data-elements/...`, by the form its API route gets |

- **The release is always in it.** `/ncit@current/concepts/C4817` is accepted and leads to the address with the release
  of today, so a copied link never changes its meaning.
- **As parameters,** only where they differ from the default: the arrangement (`view=graph-table`, `table-graph`,
  `table`, `graph`; the default is side by side) and the table's filter, order and page.
- **Not in it:** the divider's place, which the browser remembers, and what was opened or moved in the graph.
- Every first part holds an `@`, so no page can take the address of an API route.

## Large concepts

Of 213,524 concepts, 285 have more than 100 children and five more than 1,000; US County, C107687, has 3,234.

- **The table loads up to 1,000 children,** in pages of 100, then sorts and filters all it has. Beyond that it says
  "1,000 of 3,234 children loaded" beside the filter.
- **The graph draws the first 100** and says so. Any other is brought in from the table.
- **A filter narrows the table alone,** and the page says that the graph still shows all.
- **Semantic types come second,** by batch read. Ordering and filtering by them waits until all are there. For the 923
  children of Monoclonal Antibody that is ten requests and 1.75 MB, since only the full view holds the type.

## Limits

Proposals, to be confirmed by measurement in #114 and #119, on the owner's Mac against the whole release, at the 95th
percentile, with the browser's store empty.

| What | At most |
| --- | --- |
| Script for the concept page until its text and table stand, compressed | 100 kB |
| Script for the graph, compressed, loaded after the text and only where a graph is drawn | 190 kB |
| Name, definition and paths on the screen | 1 s |
| A table of up to 100 relations | 1 s |
| A table of 1,000 children, semantic types included | 3 s |
| The graph, after its data are there | 0.5 s |
| A filter or an order in a table of 1,000 | 0.1 s |

The first line is the tight one: by their own figures the table takes 29.5 kB, Svelte 14.2 kB and SvelteKG's part before
the drawing 18 kB. SvelteKit and our own pages share the rest. The drawing itself is 168 kB.

## Accessibility

WCAG 2.2, level AA.

- Whatever the graph can do can also be done from the table or the graph as text.
- No meaning rests on colour alone: "Retired" is a word, a parent is called a parent.
- The divider moves by arrow keys. Each arrangement has a name for a screen reader and a tooltip.
- At 400 % zoom, or in a window under 900 px, the views stand one below the other and the page scrolls.
- Reduced motion and the system's light or dark setting are followed.
- **Open:** a test by a person with a screen reader on Windows. Nobody has been found for it yet.

## Safety

- A release's text is shown as text and never as page code; links are made only from codes and addresses of our own form.
- `default-src 'self'; script-src 'self'; style-src 'self'` from the first day, with the one allowance for
  SvelteKit's own style attribute that both packages' guides describe. No source outside the service is loaded.
- The pages use only the public API (D31), read only, and keep no account and no cookie.

## Built with

SvelteKit with TypeScript, built to static files (`adapter-static`), served by `oncospec serve` when asked for (#114).
SvelteKit, because ONTOPRISM's pages, the model for these (D7), use it, and because it brings addresses, history and
the announcement of a new page to screen readers, which plain Svelte would leave to us. If its weight breaks the first
limit, that choice is looked at again before a page is built on it. Look and colours follow ONTOPRISM; the arrangement
follows the mockup the owner approved.
