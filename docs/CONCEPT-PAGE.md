# The first web pages: design sheet

What the start page and the concept page of milestone M4, step 1, are held to (#112; decisions: D7, D20, D31). For
people who curate or look up NCIt concepts. The owner approved the tasks and the design on 2026-12-26 (D31). Every
figure from NCIt is from release 26.09d.

## Tasks

The pages are judged by these five. Each names a real case, what the user does, and when it is done. #119 has a fresh
tester walk them with only the page.

| #   | Question                                       | Case                                                                             | What the user does                                                         | Done when they can say                                                                                                                   |
| --- | ---------------------------------------------- | -------------------------------------------------------------------------------- | -------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | **What is this code, and is it still in use?** | A data file says C4817                                                           | Types the code, reads                                                      | Ewing Sarcoma, NCI's definition of it, and that it is in use                                                                             |
| 2   | **Where does it stand?**                       | C4817 again                                                                      | Opens all paths; opens a parent in the graph to see what stands beside it  | It has 2 parents and 4 paths to the top, and which concepts share a parent with it                                                       |
| 3   | **Which concept is the most exact?**           | A record says "recurrent soft tissue sarcoma", the user starts at Sarcoma, C9118 | Filters its 27 children by "recurrent", opens the one found, filters again | C139002, Recurrent Soft Tissue Sarcoma                                                                                                   |
| 4   | **What became of this old code?**              | Older data say C6642                                                             | Types the code, reads the notice, follows its link                         | It was merged into C6606, Mediastinal Sarcoma, on 2026-08-31, and C6606 is in use                                                        |
| 5   | **How do I get there without a code?**         | The user wants malignant neoplasms                                               | Walks down from the top concepts                                           | C9305, after five choices: Disease, Disorder or Finding; Disease or Disorder; Neoplasm; Neoplasm by Special Category; Malignant Neoplasm |

Each task ends with something to take along: a button copies the code with its name, another a link to the same view
of the same release. Each can be done by keyboard alone, and without the graph. Task 4 also holds for a code that only
the history file knows, such as C227507, merged into C191688.

Search by name was not in step 1 (D30) and came after it (#42, D34). Task 5 stays the way for who has no name to type.

## The three pages

**Start.** The field that every page has at its top, for a name or a code; the choice of the release; and under "Browse all
concepts" the same tree as on a concept's page (D48), which begins with the top concepts, all closed, each with its code
and the number of its children. Children open in place, 30 at a time. The page keeps the tree of each release until it is
loaded anew, so that Back finds the same rows open at the same place, and nothing is read twice. "Retired Concept" stands
apart below the tree, found by that name.

**Concept,** from top to bottom:

1. Name, code, semantic type, and its stage (D45): "Active", "Deprecated", "Obsolete" or "Retired", with a mark for all but
   the first, and a second mark for a header and for a provisional or pending concept. For a retired code a notice says
   when and into what. A concept that others were merged
   into says under its status what it "took the place of", each code once with its mark and a link, and, for up to five
   of them, how many data elements still use each, as a link to that list (#205). Under the name stand links to the parents, the first five and the rest on request, and the same
   at the top of a part that fills the window (D46).
   **Below it stand four panes (#206, D48):** the details (point 2), the hierarchy (3), the relations (4) and their graph.
   In a window of 900 by 600 px or more each scrolls by itself. The reader divides them with three grips, by mouse, finger
   or arrow keys: one between details and hierarchy, one between table and graph, and one line between above and below. No
   pane becomes smaller than a quarter. At the start 40 % of the height is above the line, and "Reset the panes" brings
   that back. The panes fill what the window leaves under the name, but are never lower than 34rem, or 44rem in a window
   under 1,100 px, where the lines wrap more; then the page scrolls. At the start the table shows three to five rows at
   1,440 by 900 px and one or two at 1,280 by 720 px, and a large graph leaves some names out: the line between above and
   below, or the button in the pane's corner, gives them their room. The details have no such button, since they are text
   that scrolls. In a smaller window and in print the panes stand one below the other at their own height.
2. The definition of NCI first, other sources' definitions folded. Synonyms. Mapped codes and history, folded.
   **The mapped codes** (#205, D47) are those the release itself states: each value of GDC once, with the fields that have
   it, and each code of ICD-O-3.2 with its term, the kind of the term and the relation as the release writes it. The line
   that opens them says how many there are. Entries of ICD-O-3.1 and of other terminologies are counted and not shown.
3. Hierarchy: one tree (#138), open from the top to the concept along its first paths, one through each parent and at
   least three (D46), with the exact number of paths and of those shown: each is one marked place of the concept in the
   tree. Above it a link leads to all top concepts. More than half of all concepts have
   one path, 2,189 have more than 100, and one has 2,061; they are added by 3, then to 100, then by 100, as the API gives
   them. Beside the paths a tree says only how many children it leaves out ("+14 more"), and reads them, 100 at a time,
   when asked. An arrow opens and closes a row; a name is a link. What was opened is not in the address. The arrows are
   not offered to a screen reader, which opens rows with the tree's keys; where it has none (a double tap on a phone
   follows a link), whatever the tree shows can be reached by its links. What is chosen in the table or the graph is
   marked in the tree too, where it is in sight.
4. Parents and children: table and graph, linked. A neighbour without children is said to
   have none, in words, and looks like an end in the graph: a bare 0 reads as unknown.
   **Other relations** (#154; the owner agreed to them from two pictures on 2026-12-29) stand in the same section, in
   three groups beside "Parents and children": roles, associations, and what other concepts state of this one. Each is a
   table alone. The page reads the first page of the API's two lists (what the concept states, what others state of it)
   for the groups' numbers, and the rest when a group is opened. A relation is told in words made from the release's
   label, which stands in the words' `title`. One that the release marks as `excluding` begins with a red "Excludes", so
   that it never reads as if it held; or with "Absence", where the label itself says "absent" (one row in 26.09d; the
   owner's yes, 2026-12-29); or, for any other label, with "Does not hold". Of a role inside a `unionOf` the row says
   "one of several alternatives", unless it stands in every member of the union and so always holds (four roles in
   26.09d). Only what the release states of the concept itself is shown, not what holds for it through its parents, and
   the page says so.
   **Data elements** (#205) are a fifth group: those of caDSR's current export that name exactly this concept, labelled NCI Thesaurus or CTCAE (D52), with their
   statuses and what they use it as, 100 at a time, each a link. The export is named. All are listed at first, also
   those that caDSR has retired and archived; one button for each role and a switch for the retired ones narrow the list.
   The related data elements on a data element's own page start the other way round, with the retired ones left out.
   Where the concept has narrower ones, the switch "Include narrower concepts" (#230, D56) lists the data elements that
   use any of them too, and has their number. Each row then says which concepts matched, each narrower one a link, and
   what it is used as: "Limb: Property, Value “arm”", the value being the one that the data element stores. A row shows the
   first 10 uses and the number of the others; the data element's own page lists all its concepts. The buttons for the roles
   have no numbers then. The group can be opened also where no data element names the concept itself.
   Data elements that write the code without such a label are not listed; their number is told (63 for C3099), and the
   button can be pressed for that alone. The number on the button is read after the page stands and never holds it up. Without an export the group says so.
   Until the list of another role or of the switch is there, the one before stands with its buttons, so the focus stays
   on the pressed one; where it does not come, the page says so there and offers "Try again".
   "Every member" is every member that has a role: the API numbers the members and does not say how many there are.
   A change of group takes the graph out of the page: the rows chosen, the filter, the
   order and the page come back, the drawing's zoom and moved nodes do not.
5. The API requests behind the page, folded.

**Search** (#42; the owner agreed to it from three pictures on 2026-12-29). The concepts with the words typed in their
names, in the order of the API: name and code, status, semantic type, number of children, and "found by another of its
names" where a synonym matched best. Above them stands which way the words were matched. Twenty rows, and a button for
twenty more; no page numbers, since the API reads a page only from the one before it, and no sorting or filter, which
would act on the rows shown alone. Back from a concept finds the rows as they were left.

- **All of the words first** (#205, D54). A text of several words finds the concepts with a name that holds all of
  them, and the total is told as "concepts with all of the words". A link "Show also those with some of the words", with
  their number once it has come, writes `&words=some` into the address; where they are no more, there is no link. The
  choice belongs to its text: a stage, another release, Back and "Copy link" keep it, the next text does not.
- **Where no concept has all of them** (at the stages shown), the page says "No active concept has all of these words in
  one name. These have some of them." and shows those with any of them, told as "concepts with at least one of the
  words", which is no number of useful results. A text of one word is searched so at once.
- **A search by meaning** compares any of the words and says that a concept need not have all of them. Where it does not
  answer, the words are searched by the two rules above.
- **What is typed is not changed without saying so.** Under "How is this ordered?": "Letter case and accents make no
  difference, and signs separate words, so “IL-2” is searched as “IL” and “2”."

- **One field for both.** A text that begins with a code opens its concept, but only where the release or its history
  knows the code: "C3" and "C1 Esterase Inhibitor" are names in NCIt. Two names of 26.09d are the code of another
  concept: "C225" (Cetuximab) opens Recombinant Interferon Alfa and "C77032" opens Calcium Hydroxide. A second word, as
  in "C225 antibody", searches them.
- A release without an index says that it cannot be searched.

**Stages in the search** (#203, D45; the owner agreed to it from a picture on 2027-01-01). A concept is active, deprecated,
obsolete or retired, and only an active one is for new work.

- **A search starts with active concepts only.** One group of buttons under the heading, "Show concepts", has the steps
  "Active", "+ deprecated", "+ obsolete" and "+ retired". Each step shows the ones before it too. The step stands in the
  address (`&upto=retired`; nothing for active alone) and stays from one search to the next. "+ deprecated" is there only
  where this search has such a concept, or the address asks for that step: no concept of 26.09d has reached it.
- **A line says what is left out,** by words, counted as the results are (with all of the words, or with at least one):
  "Left out: 7 obsolete and 119 retired concepts with at least one of the words", or "Nothing is left out." A search by meaning leaves out more than the words tell, so there it says "Left out:
  deprecated, obsolete and retired concepts; none of them has one of the words." The numbers are `total` of the search by words, one request for each stage left out,
  which the results do not wait for. Where that search is not built, the line names the stages without numbers.
- **A search by meaning that does not answer now** gives what the words find instead. The page says so above the results and
  offers to try again; the next visit asks by meaning again.
- **A concept whose preferred name is exactly the text typed,** letter case aside, stands above the results also where its
  stage is left out, marked and with "shown because its name is what you typed". Typing its code opens its page, as before.
  The requests of the line bring it: a name equal to the text comes first in each.
- **What is not active carries a mark** wherever a concept stands with its status: "Deprecated", "Obsolete", "Retired". The
  word for the others is "Active", in place of "In use". A header has the mark "Header, not for coding" beside it, a
  provisional or pending concept "Provisional" or "Pending Approval".
- "What do these words mean?" gives the release's own definitions of the statuses, read whole from its concepts C43634 to
  C43637 when the reader opens it, and says where the release has none. It names the stages as OncoSpec's reading.

Hierarchy, table and graph can each take the whole window (#140), by a button in the tile's upper right corner; the same
button, or Escape, brings the page back as it was, where it was. The tile stays where it is in the page and lies over
the rest, which is shut off as long (`inert`); it is then a dialog. The button is a toggle with one name in both states,
so a screen reader tells the change as its state. An Escape in a filter with text empties the filter first. The graph is laid out anew
for the window's shape. A followed link opens its page at the usual size, and none of this is in the address. It is not
the browser's own full screen: Safari on the iPhone has that for videos only.

Beside the name stand two buttons: copy the code with its name (`C4817 Ewing Sarcoma`), and copy the link.

In a release built without its history file the page says that its history is not published. Task 4 cannot be done
there.

Every page that shows content names its release, carries the licence with its attribution (the history route's, which
names the history file, where history is shown), and says that OncoSpec is no NCI service. What the release lacks is
said to be absent, never filled in.

Only the concept itself, or the data element itself, can fail its page. A part beside it that does not come (history,
paths, parents, children; object class, property, value domain) says so in its own place with "Try again", and the page
says nothing that only that part could tell: no "none", no "top concept", no count, and no graph without both lists.

**The graph** shows the concept in the middle, its parents above it and its children in columns at both sides, by name
alone. The code and the number of children of a chosen concept stand in a line under the graph. A parent has a mark of
its own, which the legend explains, also where it stands among children after an opening. This changes the drawing
approved on 2026-12-26, which had boxes with name, code and number, and the children below; the owner agreed on
2026-12-28, because in this form every name of the first picture can be read (#118).

Pointing and choosing go both ways between graph and table. Opening a neighbour adds its parents and the first 40 of its
children and puts it in the middle, up to 500 concepts in all; then the page says that the graph is full and offers to
open the neighbour as a page. What is opened is not in the address, and the page says so.

**While a grip moves,** the graph keeps its view. It is laid out anew when it fills the window and when it is back.

## Addresses

A page's address is the API's address of the same thing, without `/terminology`:

| Page           | Address                                                                                                                                         |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| Start          | `/` for the current release, `/ncit@26.09d` for a chosen one                                                                                    |
| A concept      | `/ncit@26.09d/concepts/C4817`                                                                                                                   |
| A search       | `/ncit@26.09d/search?q=herceptin`; with the switch "Nearby concepts" on, `&nearby=on` (D43); with obsolete concepts too, `&upto=obsolete` (D45) |
| A data element | `/ncit@26.09d/data-elements/2181650@1`: read from the caDSR export that is current, its concepts with this NCIt release                         |

- **The release is always in it,** but for the start page of the current one. `/ncit@current/concepts/C4817` is accepted
  and replaced by the address with the release of today, also in the browser's history, so Back does not loop and a
  copied link never changes its meaning.
- **Parameters,** only where they differ from the default:

  | Name     | Values                                                                    | Default              |
  | -------- | ------------------------------------------------------------------------- | -------------------- |
  | `group`  | `roles`, `associations`, `others`, `data-elements`                        | parents and children |
  | `filter` | text, at most 200 characters                                              | none                 |
  | `order`  | `relation`, `name`, `type`, `children`, with `-` before it for descending | the API's order      |
  | `page`   | a whole number from 1                                                     | 1                    |

  An unknown parameter or value is not followed: the default is shown, and the page says so. A name that is no short word
  is not quoted, since it could say anything.

- **An old `view`** (`side`, `graph-table`, `table-graph`, `table`, `graph`) chose one of five arrangements until D48. Its
  links open the four panes, and it is taken out of the address.
- **A data element** (#172) has the release of NCIt in its address, since its concepts, the links to them and what is
  narrower or broader hang on it. The caDSR export is always the current one (D37), so no address names it; the page does.
  What is chosen in the grid stands in `class` and `property`, only together, and `domain`, by the names of the grid's
  groups: `?class=same&property=same&domain=overlap`.
  - **Its permissible values** (#205) stand below its three parts, in the order of the export, 20 at first and 100 more
    on request, each with its meaning and all concepts of the meaning. A code of another terminology that caDSR's export
    holds, as MedDRA's, stands there with the name of that terminology and is no link (D50).
  - **Each concept stands in the export's order,** with the name that the export gives it and, where that differs, the
    name in the NCIt release. One that is deprecated, obsolete or retired is set apart: the word first, then an outline
    and a colour, and under it what took its place, as a link, or that the release names nothing. None is ever left out
    (D47).
  - **What it is for:** a curator sees whether there is already a data element like this one, and in which of its three
    parts another differs: "15 of them differ only in the value domain".
  - **The grid says fewer words than the table.** Its "same primary", "narrower" and "broader" are the table's. "Not
    related" holds the table's "no primary concept" too. Of the value domains, "same" holds the same domain and the same
    meanings; "overlap" holds "all these meanings and more", "part of these meanings", "half or more in common" and "same
    kind of entry".
  - **Retired and archived ones** are left out at first, since a data element's relatives are for reuse. The switch "Hide
    what caDSR has retired and archived (N)", on at first, says how many and shows them: counts, groups and list follow
    it, and a shown one carries its status. N is the difference of two reads of the counts; the second is made after the
    first and holds nothing up. Where only retired ones are related, the page does not say that none is.
  - A change of the release keeps the data element and drops the choice, since the words can differ in another release.
- **Group, filter, order and page do not go along** to the next concept, through a search, or to another release. Filter, order and page are those of the parents and children; the other groups' own are not in the address.
- **The switch of a search goes along** to the next search and to another release, and not to a concept's page. Turning it
  writes the address without a step in the browser's history; the results stay as they are.
- **Not in it:** the places of the grips, what was opened or moved in the graph, the role and the switch of the list of
  data elements that use a concept, and the switch of the related data elements.
- **What Back and Forward bring back,** held in memory until the page is loaded anew: the role, the switch and the rows
  added of the data elements that use a concept; the opened permissible values; the switch and the rows of the related
  data elements; the place in the details' and the table's pane. A link followed anew begins fresh. What was opened in
  the hierarchy is not brought back, nor its place.
- **While the reader types a filter** the address is written at most four times a second: WebKit refuses more than 100
  writes in 10 seconds, and then follows no link (#119).
- **What the server answers.** A page is one built shell. The server gives it for `/` and for a GET whose first part has
  the form `{terminology}@{version}`. The built files lie under `/_app/`, beside `/favicon.svg`. These are reserved, as
  the API's `/terminology`, `/platform`, `/registry` and `/openapi.json` are. Every other path keeps the API's
  `unknown-route` problem.
- **A code or a release that does not exist** gets the shell with status 200, and the page's own message. That is enough
  on the owner's computer and is looked at again before others get the pages.

## Large concepts

Of 213,524 concepts, 285 have more than 100 children and five more than 1,000; US County, C107687, has 3,234.

- **The table loads all children, up to 5,000,** in pages of 100, then sorts and filters all it has. No concept of 26.09d
  has more. One that had would say "5,000 of 6,000 children loaded" beside the filter, and a filter that finds nothing
  says "No matching rows. Only 5,000 of 6,000 children are loaded and searched." So it does wherever fewer rows are held
  than were counted, for whatever reason. The first limit was 1,000: a tester (#119) filtered US County for a county that
  exists, was told that no row matches, and believed it.
- **The graph draws all parents and the first 40 children** and says so. Any other child is brought in from the table.
  Tried on 26.09d (#118) with 16 concepts, 307 names, in a window of 1,280 x 900 px: "Graph only" writes every name whole.
  Side by side long names end in "…", whole once pointed at, and one name had no room. With 99 children about half of the
  names have none.
- **A filter narrows the table alone,** and the page says that the graph still shows all.
- **Semantic types come with the rows** (#159, D38): every list of the API states them, so an order by type needs nothing
  more than an order by name. Until then they were read in batches of full concepts: for the 3,234 of US County 0.25 s
  and 33 requests.

- **The other relations** are read to 5,000 of a list too, and the table says where there are more: value sets with many
  members are named by up to 33,183 other concepts. Roles and associations are one list, so where a page of it does not
  come, the table of either tells the number of both.

## Limits

Proposals, to be confirmed by measurement in #114 and #119, on the owner's Mac against the whole release, at the 95th
percentile, with an empty browser cache. Sizes are compressed with gzip.

| What                                                                                     | At most |
| ---------------------------------------------------------------------------------------- | ------- |
| Script for the concept page until its text and table stand, and for the page of a search | 100 kB  |
| Styles                                                                                   | 20 kB   |
| Script for the graph, loaded after the text and only where a graph is drawn              | 200 kB  |
| Name, definition and paths on the screen                                                 | 1 s     |
| A table of up to 100 relations                                                           | 1 s     |
| A table of all children, also of 3,234                                                   | 2 s     |
| The graph, after its data are there                                                      | 0.5 s   |
| A filter or an order in that table                                                       | 0.1 s   |
| From a choice in the graph to the table, and back                                        | 0.1 s   |
| The first 100 paths in the tree                                                          | 1 s     |
| A key in the tree, to the next row                                                       | 0.1 s   |

What three pages or more share is built as one file (`web/vite.config.ts`). As many small files it weighed 2 kB more, and
the tree of the start page took the concept page over its limit. Since 1 January 2027 that file also holds
the helpers of SvelteKit that three pages share, which makes every page about 1 kB lighter; and the script for the mapped
codes comes only for a concept that has some, before the page is shown, so that nothing on it moves.

By the packages' own figures the table takes 29.5 kB and Svelte 14.2 kB, so SvelteKit and our own pages have 56 kB of
the first line. An empty SvelteKit page was measured in #114: 33 kB with Svelte, which leaves about 37 kB for our own
pages. The graph was put at SvelteKG's 18 kB and its drawing of 168 kB, and its limit at 190 kB. Measured on the built page
(#118), the package's part that we use is 192 kB and our own 2 kB, so the limit is 200 kB. With SvelteKG 0.5.0 the two are 199.4 kB
together (31 December 2026).

Measured for the tree (#138) on 28 December 2026, on the owner's Mac against release 26.09d, in headless Chromium, with
C162272: its first 100 paths, 973 rows, stood 0.06 s after the press; a key took at most 0.02 s.

Measured for the table (#116) on 27 December 2026, on the owner's Mac against release 26.09d, in headless Chromium,
10 times each with an empty cache, 95th percentile:

| What                                                                        | Measured          |
| --------------------------------------------------------------------------- | ----------------- |
| Script of the concept page with its table; styles                           | 82 kB; 4.6 kB     |
| The table of C4817 (12 rows) and of C9118 (29 rows)                         | 0.08 s and 0.06 s |
| 1,000 children of C107687                                                   | 0.15 s            |
| The same, ordered by semantic type for the first time, read in batches then | 0.08 s            |
| A filter there                                                              | 0.03 s            |

Measured for the whole page (#119) on 29 December 2026, on the owner's Mac (M4 Max) against release 26.09d, in Chromium
with the graphics card, 20 times each with an empty cache, 95th percentile:

| What                                                                                    | Measured               |
| --------------------------------------------------------------------------------------- | ---------------------- |
| Name, definition and paths: C4817, C9118, C20401, C107687, and C162272 with 2,061 paths | 0.08 to 0.13 s         |
| The table of C4817 and of C9118                                                         | 0.08 s                 |
| All 3,234 children of C107687                                                           | 0.36 s                 |
| The same, ordered by semantic type for the first time, read in batches then             | 0.25 s                 |
| A filter or an order there; a choice from table to graph, and back                      | 0.04 s; 0.03 s, 0.02 s |
| The graph, after its data are there                                                     | 0.06 s                 |

With the processor slowed four times, and in Firefox and WebKit, every limit held too. Without a graphics card the browser
draws the graph by software, about 0.67 s after its data, which is over the limit. 490 views of 370 concepts, among them
the largest, at 1,440 and 390 px, said what the API says, without an error.

**Runtime dependencies** (D20): Svelte, SvelteKit, SvelteDT, SvelteKG, and what these bring. Each further one is
justified in its pull request.

## Accessibility

WCAG 2.2, level AA.

- Whatever the graph can do can also be done from the table or the graph as text.
- No meaning rests on colour alone: "Retired" is a word, a parent is called a parent.
- After a move to another concept the focus is on its heading. Moving a grip keeps focus and scroll places.
- Tab goes through the panes as they are read: details, hierarchy, table, graph.
- "Skip the table", the first Tab stop of the table, leads to the graph: a page of the table has a hundred stops.
- Each grip has a name for a screen reader and a tooltip. It moves by arrow keys, Home and End, and a press without a
  drag takes it on to the next of three places.
- At 400 % zoom, or in a window under 900 by 600 px, the views stand one below the other and the page scrolls.
- Reduced motion and the system's light or dark setting are followed.
- **Open:** a test by a person with a screen reader on Windows. Nobody has been found for it yet.

## Safety

- A release's text is shown as text and never as page code; links are made only from codes and addresses of our own
  form.
- **The policy, from the first day, as a header:** `default-src 'self'; script-src 'self'; style-src 'self'; object-src
'none'; base-uri 'none'; frame-ancestors 'none'`, with `X-Content-Type-Options: nosniff`. Two allowances by hash,
  never `'unsafe-inline'`: SvelteKit's own style attribute, which both packages' guides describe, and the script in its
  built shell (SvelteKit writes that hash itself). A browser test plants an inline script and sees that it does not run.
  No source outside the service is loaded.
- **The browser's console** holds no error and no refusal of the policy; a browser test holds that. The browsers' own
  warnings about the drawing are not covered: Firefox tells of a WebGL context that is given back and of slower drawing,
  headless Chromium of a wait for the graphics card. None has an effect that was seen (#118, told to SvelteKG).
- The pages use only the public API (D31), read only, with no account and no cookie. The browser keeps the places
  of the three grips and whether the hierarchy is folded, and nothing else.

## Built with

SvelteKit with TypeScript, built to static files (`adapter-static`), served by `oncospec serve` when asked for (#114).
SvelteKit, because ONTOPRISM's pages, the model for these (D7), use it, and because it brings addresses, history and
the announcement of a new page to screen readers, which plain Svelte would leave to us. If its weight breaks the first
limit, that choice is looked at again before a page is built on it. Look and colours follow ONTOPRISM; the panes
follow the picture the owner approved (D48).
