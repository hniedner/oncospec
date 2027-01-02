"""The data elements related to one (B14, D39): what the loader derives for them from an export's tables, and the query
that finds, words and orders them.

An element is compared by its object class, its property and its value domain, each told in words. A component is
compared by its concept set, the codes of its concepts whatever their terminology, and by its primary concept; NCIt's
hierarchy is joined from a release when it is asked. A meaning is the set of its concepts' codes, or itself without any.
"""

from typing import Final

from oncospec.cadsr import NCIT_ORIGINS

# Derived in the load, so that no state file changes: `related_sets` the concept set of each item that holds concepts,
# `related_elements` one row for each data element with its keys and statuses, numbered in the order of the lists (D37),
# `related_domains` one for each value domain, `related_meanings` and `related_values` one for each domain and meaning,
# and each domain and written value.
_BLANKS: Final = (
    r"E' \t\n\v\f\r\u0085\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    r"\u2028\u2029\u202f\u205f\u3000'"
)
"""What is trimmed at both ends of a code and of a written value: every blank of Unicode, as the builder trims."""

_ORIGINS: Final = ', '.join(f"'{origin}'" for origin in NCIT_ORIGINS)  # as SQL lists them
TABLES: Final = r"""
create table {schema}.related_sets as
select kind, public_id, version,
    string_agg(distinct code, '|' order by code) as codes,
    (array_agg(code order by place) filter (where main))[1] collate "default" as main,
    coalesce((array_agg(origin in (NCIT_ORIGINS) and code ~ '^C[0-9]+$' order by place)
        filter (where main))[1], false) as ncit
from (
    select i.kind, i.public_id, i.version, place, btrim(c->>'PREFERRED_NAME', BLANKS) collate "C" as code,
        c->>'PRIMARY_FLAG_IND' = 'Yes' as main, c->>'ORIGIN' as origin
    from (
        select 'object class' as kind, public_id, version, document from {schema}.object_classes
        union all select 'property', public_id, version, document from {schema}.properties
        union all select 'representation', public_id, version, document from {schema}.representations
    ) i, jsonb_array_elements(i.document->'ConceptDetails') with ordinality as d(c, place)
) concepts group by kind, public_id, version;

create table {schema}.related_domains as
select row_number() over (order by d.public_id, d.version)::int as domain, d.public_id, d.version,
    (select count(*)::int from {schema}.permissible_values p where p.value_domain_id = d.public_id
        and p.value_domain_version = d.version) as held,
    case when d.document->>'Datatype' ~* 'DATE|TIME|ISO21090TS|HL7TS' then 'date'
        when d.document->>'Datatype' ~* 'NUMBER|INT|REAL|DOUBLE|FLOAT|DECIMAL|LONG|SHORT|(^|[^A-Z])NUMERIC$'
            then 'number'
        when d.document->>'Datatype' is not null then 'text' end as type,
    d.document->>'UnitOfMeasure' as unit, r.codes as representation
from {schema}.value_domains d
left join {schema}.related_sets r on r.kind = 'representation'
    and r.public_id = d.document->'Representation'->>'PublicId'
    and r.version = d.document->'Representation'->>'Version';
alter table {schema}.related_domains add primary key (domain);

create table {schema}.related_elements as
select row_number() over (order by e.public_id::bigint, e.version::numeric, e.version collate "C")::int as element,
    e.public_id, e.version, e.document->>'LONGNAME' as long_name,
    (e.document->>'WORKFLOWSTATUS') is distinct from 'RETIRED ARCHIVED' as live,
    nullif(e.document->>'WORKFLOWSTATUS', '') as workflow_status,
    nullif(e.document->>'REGISTRATIONSTATUS', '') as registration_status,
    c.public_id || '@' || c.version as concept, d.domain,
    o.codes as class_codes, o.main as class_main, coalesce(o.ncit, false) as class_ncit,
    p.codes as property_codes, p.main as property_main, coalesce(p.ncit, false) as property_ncit,
    (select string_agg(distinct code, '|' order by code)
        from regexp_split_to_table(concat_ws('|', o.codes, p.codes), '\|') code where code <> '') as codes
from {schema}.data_elements e
left join {schema}.data_element_concepts c on c.public_id = e.document->'DATAELEMENTCONCEPT'->>'PublicId'
    and c.version = e.document->'DATAELEMENTCONCEPT'->>'Version'
left join {schema}.related_domains d on d.public_id = e.document->'VALUEDOMAIN'->>'PublicId'
    and d.version = e.document->'VALUEDOMAIN'->>'Version'
left join {schema}.related_sets o on o.kind = 'object class'
    and o.public_id = c.document->'ObjectClass'->>'PublicId' and o.version = c.document->'ObjectClass'->>'Version'
left join {schema}.related_sets p on p.kind = 'property'
    and p.public_id = c.document->'Property'->>'PublicId' and p.version = c.document->'Property'->>'Version';
alter table {schema}.related_elements add primary key (element);

create table {schema}.related_meanings as
with keyed as (
    select distinct d.domain, coalesce(
        (select string_agg(distinct x->>'code', ' ' order by x->>'code')
            from jsonb_array_elements(m.document->'parsed_by_builder'->'concepts') x),
        p.value_meaning_id || '@' || p.value_meaning_version) collate "C" as key
    from {schema}.permissible_values p
    join {schema}.related_domains d on d.public_id = p.value_domain_id and d.version = p.value_domain_version
    left join {schema}.value_meanings m on m.public_id = p.value_meaning_id and m.version = p.value_meaning_version
), numbered as (select domain, dense_rank() over (order by key)::int as meaning from keyed),
held as (
    select n.meaning, count(*)::int as elements from numbered n join {schema}.related_elements e using (domain)
    where e.live group by n.meaning
)
select domain, meaning, coalesce(elements, 0) as elements from numbered left join held using (meaning);

create table {schema}.related_values as
select distinct d.domain, dense_rank() over (
    order by lower(btrim(p.document->>'VALIDVALUE', BLANKS) collate "und-x-icu"))::int as value
from {schema}.permissible_values p
join {schema}.related_domains d on d.public_id = p.value_domain_id and d.version = p.value_domain_version
where btrim(p.document->>'VALIDVALUE', BLANKS) <> '';

alter table {schema}.related_domains add column meanings int not null default 0,
    add column written int not null default 0;
update {schema}.related_domains d set meanings = m.n
from (select domain, count(*)::int n from {schema}.related_meanings group by domain) m where d.domain = m.domain;
update {schema}.related_domains d set written = v.n
from (select domain, count(*)::int n from {schema}.related_values group by domain) v where d.domain = v.domain;

create unique index on {schema}.related_elements (public_id, version);
create index on {schema}.related_elements (concept);
create index on {schema}.related_elements (domain);
create index on {schema}.related_elements (codes);
create index on {schema}.related_elements (class_codes);
create index on {schema}.related_elements (property_codes);
create index on {schema}.related_elements (class_main);
create index on {schema}.related_elements (property_main);
create index on {schema}.related_meanings (domain, meaning);
create index on {schema}.related_meanings (meaning, domain);
create index on {schema}.related_values (domain, value);
create index on {schema}.related_values (value, domain);
analyze {schema}.related_sets, {schema}.related_domains, {schema}.related_elements,
    {schema}.related_meanings, {schema}.related_values;
""".replace('BLANKS', _BLANKS).replace('NCIT_ORIGINS', _ORIGINS)

COMPONENT_WORDS: Final = (
    'same-concepts',
    'same-primary-concept',
    'narrower',
    'broader',
    'no-primary-concept',
    'not-related',
)
"""How another element's object class or property stands to this one's; the query writes a word as its place here."""

DOMAIN_WORDS: Final = (
    'same-value-domain',
    'same-meanings',
    'all-meanings-and-more',
    'part-of-meanings',
    'half-or-more',
    'same-kind-of-entry',
    'same-words',
    'some-in-common',
    'not-related',
)
"""How another element's value domain stands to this one's, as above."""

TIES: Final = ('other-version', 'same-data-element-concept', 'same-concepts-divided-differently')

SHOWN: Final = 8
"""How many groups are answered at one place; the others are only counted."""

# Where a word stands in the answer of the groups, in the order of the words above.
_COMPONENT_SIDES: Final = ('sameConcepts', 'samePrimary', 'narrower', 'broader', 'otherwise', 'otherwise')
_DOMAIN_SIDES: Final = ('sameValueDomain', *['groups'] * 5, 'otherwise', 'groups', 'otherwise')

_SAME: Final = """select '{kind}' as kind, {kind}_main as code, 1 as word, null::int as steps from me
    where {kind}_main is not null"""
_BELOW_AND_ABOVE: Final = """
    union all select '{kind}', c.descendant, 2, min(c.depth) from me join {terminology}.closure c
        on c.ancestor = me.{kind}_main where me.{kind}_ncit and c.depth > 0 group by c.descendant
    union all select '{kind}', c.ancestor, 3, min(c.depth) from me join {terminology}.closure c
        on c.descendant = me.{kind}_main where me.{kind}_ncit and c.depth > 0 group by c.ancestor"""

# Parameters: $1 and $2 the element, $3 how many elements a meaning may be common to and still tie two, $4 whether
# elements retired and archived are listed too. `near` holds the primary codes related to this element's.
_WORDED: Final = """
with me as materialized (select * from {schema}.related_elements where public_id = $1 and version = $2),
-- One row, empty where the element has no value domain.
mine as materialized (select d.* from me left join {schema}.related_domains d using (domain)),
near as materialized (
    {near}
),
shared as materialized (
    select o.domain, count(*)::int as n, bool_or(o.elements <= $3) as seldom
    from me join {schema}.related_meanings m on m.domain = me.domain
    join {schema}.related_meanings o on o.meaning = m.meaning group by o.domain
),
alike as materialized (
    select o.domain, count(*)::int as n
    from me join {schema}.related_values v on v.domain = me.domain
    join {schema}.related_values o on o.value = v.value group by o.domain
),
by_class as materialized (
    select e.element, e.property_codes, e.property_main, e.property_ncit
    from me join {schema}.related_elements e on e.class_codes = me.class_codes
    union
    select e.element, e.property_codes, e.property_main, e.property_ncit from near n
    join {schema}.related_elements e on e.class_main = n.code and (e.class_ncit or n.word = 1)
    where n.kind = 'class'
),
listed as (
    select b.element from by_class b, me where b.property_codes = me.property_codes
        or b.property_main = me.property_main
        or b.property_ncit and b.property_main in (select code from near where kind = 'property')
    union select e.element from me join {schema}.related_elements e on e.class_codes = me.class_codes
    union select e.element from me join {schema}.related_elements e on e.property_codes = me.property_codes
    union select e.element from me join {schema}.related_elements e on e.codes = me.codes
    union select e.element from me join {schema}.related_elements e on e.concept = me.concept
    union select e.element from me join {schema}.related_elements e on e.public_id = me.public_id
    union select e.element from shared s join {schema}.related_domains d on d.domain = s.domain cross join mine
        join {schema}.related_elements e on e.domain = s.domain
        where s.seldom and 2 * s.n >= d.meanings + mine.meanings - s.n
),
worded as materialized (  -- so that a filter does not change how the words are joined
    select e.element, e.public_id, e.version, e.long_name, e.domain,
        e.public_id = me.public_id as other_version, coalesce(e.concept = me.concept, false) as same_concept,
        coalesce(e.codes = me.codes, false)
            and (e.class_codes, e.property_codes) is distinct from (me.class_codes, me.property_codes) as divided,
        case when e.class_codes = me.class_codes then 0
            when e.class_main is null or me.class_main is null then 4
            else coalesce(c.word, 5) end as class_word,
        case when e.property_codes = me.property_codes then 0
            when e.property_main is null or me.property_main is null then 4
            else coalesce(p.word, 5) end as property_word,
        case when e.class_codes = me.class_codes then null else c.steps end as class_steps,
        case when e.property_codes = me.property_codes then null else p.steps end as property_steps,
        case when e.domain = me.domain then 0
            when (d.held > 0) <> (mine.held > 0) then 8
            when d.held > 0 then case
                when s.n = d.meanings and s.n = mine.meanings then 1
                when s.n = mine.meanings then 2
                when s.n = d.meanings then 3
                when 2 * s.n >= d.meanings + mine.meanings - s.n then 4
                when 2 * a.n >= d.written + mine.written - a.n then 6
                when s.n > 0 then 7 else 8 end
            when d.type = mine.type and (d.unit = mine.unit
                or d.unit is null and mine.unit is null and d.representation = mine.representation) then 5
            else 8 end as domain_word,
        case when d.held > 0 and mine.held > 0 then coalesce(s.n, 0) end as shared,
        case when d.held > 0 and mine.held > 0 then d.meanings + mine.meanings - coalesce(s.n, 0) end as meanings,
        case when d.held > 0 and mine.held > 0 then coalesce(a.n, 0) end as alike,
        case when d.held > 0 and mine.held > 0 then d.written + mine.written - coalesce(a.n, 0) end as written,
        e.class_codes, e.class_main, e.property_codes, e.property_main, d.public_id || '@' || d.version as domain_key
    from listed join {schema}.related_elements e on e.element = listed.element cross join me cross join mine
    left join {schema}.related_domains d on d.domain = e.domain
    left join near c on c.kind = 'class' and c.code = e.class_main and (e.class_ncit or c.word = 1)
    left join near p on p.kind = 'property' and p.code = e.property_main and (e.property_ncit or p.word = 1)
    left join shared s on s.domain = e.domain left join alike a on a.domain = e.domain
    where e.element <> me.element and (e.live or $4)
)
"""

# A page's order: the registry's ties, the closer object class and property, the closer value domain, the fewer steps.
_ORDER: Final = """
    case when other_version then 0 when same_concept then 1 when divided then 2 else 3 end,
    least(class_word, 4) + least(property_word, 4), least(class_word, 4),
    (array[0, 0, 1, 1, 1, 1, 3, 2, 4])[domain_word + 1],
    coalesce(class_steps, 0) + coalesce(property_steps, 0),
    long_name collate "C" nulls last, public_id::bigint, version::numeric, version"""

# What names the group of a component's word: the concept set of the same primary concept, the primary concept of a
# narrower or broader one; no other word has groups. The groups are counted by it and the list is filtered by it.
_KEY: Final = 'case {kind}_word when 1 then {kind}_codes when 2 then {kind}_main when 3 then {kind}_main end'

# The object class and property of the data element `e`.
_PARTS: Final = """left join {schema}.data_element_concepts c
    on c.public_id = e.document->'DATAELEMENTCONCEPT'->>'PublicId'
    and c.version = e.document->'DATAELEMENTCONCEPT'->>'Version'
left join {schema}.object_classes o on o.public_id = c.document->'ObjectClass'->>'PublicId'
    and o.version = c.document->'ObjectClass'->>'Version'
left join {schema}.properties r on r.public_id = c.document->'Property'->>'PublicId'
    and r.version = c.document->'Property'->>'Version'"""

_COUNTS: Final = """
select class_word, property_word, domain_word, count(*)::int from worded group by 1, 2, 3 order by 1, 2, 3"""

# $5 to $7 the words asked for of each component, as places; $8 and $9 the element a page comes after; $10 to $12 the
# group asked for of each component, none where null. The size stands in the text, so that the planner knows how few
# documents it reads.
# One row at least: the total, and whether the element of $8 is in the list.
_PAGE: Final = """,
placed as materialized (
    select *, row_number() over (order by {order}) as place from worded
    where class_word = any($5::int[]) and property_word = any($6::int[]) and domain_word = any($7::int[])
        and ($10::text is null or {class_key} = $10) and ($11::text is null or {property_key} = $11)
        and ($12::text is null or domain_key = $12)
),
known as (
    select (select count(*)::int from placed) as total,
        case when $8::text is null then 0
            else (select place from placed where public_id = $8 and version = $9) end as after
),
page as materialized (
    select p.* from placed p, known k where p.place > k.after order by p.place limit {size}
)
select k.total, k.after is not null as known, p.*, v.held, e.document as element_document, o.document as class_document,
    r.document as property_document, d.document as domain_document
from known k left join page p on true
left join {schema}.data_elements e on e.public_id = p.public_id and e.version = p.version
left join {schema}.related_domains v on v.domain = p.domain
left join {schema}.value_domains d on d.public_id = v.public_id and d.version = v.version
{parts}
order by p.place"""

# One row for each group that is shown and for each other place of the answer that holds an element. A side holds at
# most {shown} groups, ordered by the closer word and the larger share of common meanings (value domains), the fewer
# steps (narrower and broader), more elements, then the domain's id and version or the codes, one by one. Each row also
# holds how many groups and elements its side has and how many elements its component.
_GROUPS: Final = """,
grouped as (  -- what a group counts is decided here: the elements of the related list, each once for each component
    select g.part, g.side, g.key, min(g.word) as word, min(g.steps) as steps, min(g.common) as common,
        min(g.together) as together, min(g.domain) as domain, min(w.element) as element, count(*)::int as count
    from worded w cross join lateral (values
        ('objectClass', (array{component_sides})[w.class_word + 1], {class_key},
            0, w.class_steps, null::int, null::int, null::int),
        ('property', (array{component_sides})[w.property_word + 1], {property_key},
            0, w.property_steps, null, null, null),
        ('valueDomain', (array{domain_sides})[w.domain_word + 1],
            case when (array{domain_sides})[w.domain_word + 1] = 'groups' then w.domain_key end,
            w.domain_word, null, w.shared, w.meanings, w.domain)
    ) g(part, side, key, word, steps, common, together, domain)
    group by g.part, g.side, g.key
),
ranked as (
    select g.*, v.public_id, v.version, row_number() over ordered as place, count(*) over held as groups,
        sum(g.count) over held as elements, sum(g.count) over (partition by g.part) as total
    from grouped g left join {schema}.related_domains v on v.domain = g.domain
    window held as (partition by g.part, g.side),
        -- The narrower concepts by use, everything else by nearness first (D39).
        ordered as (held order by g.word, case when g.side <> 'narrower' then g.steps end,
            g.common::numeric / g.together desc nulls last, g.count desc, g.steps, v.public_id::bigint,
            v.version::numeric, v.version, string_to_array(g.key, '|') collate "C")
)
select g.part, g.side, g.count, g.steps, g.word, g.common, g.together, g.groups::int, g.elements::int, g.total::int,
    d.document as domain_document, named.concepts
from ranked g
left join {schema}.value_domains d on d.public_id = g.public_id and d.version = g.version
-- One element of a group with the same primary concept: its part says which codes the export marks as NCIt's. A
-- narrower or broader concept is NCIt's, or no hierarchy would have it.
left join {schema}.related_elements x on g.side = 'samePrimary' and x.element = g.element
left join {schema}.data_elements e on e.public_id = x.public_id and e.version = x.version
{parts}
left join lateral (
    select jsonb_agg(jsonb_strip_nulls(jsonb_build_object('code', k.code, 'name', case
        when g.side <> 'samePrimary' or exists (
            select from jsonb_array_elements(
                case g.part when 'objectClass' then o.document else r.document end->'ConceptDetails') held
            where btrim(held->>'PREFERRED_NAME', BLANKS) = k.code and held->>'ORIGIN' in (NCIT_ORIGINS)
        ) then {name} end)) order by k.place) as concepts
    from unnest(string_to_array(g.key, '|')) with ordinality k(code, place)
    where g.part <> 'valueDomain'
) named on true
where g.place <= {shown}
order by g.part, g.side, g.place""".replace('BLANKS', _BLANKS).replace('NCIT_ORIGINS', _ORIGINS)

# A concept's preferred name in the release, as its own read gives it; none where the release lacks the code. A code of
# a key sorts as "C": compared as the release sorts its codes, or the lookup reads every concept.
_NAMED: Final = """(select jsonb_path_query_first(n.document, '$.annotations[*] ? (@.code == "P108").value')->>0
    from {terminology}.concepts n where n.code = k.code collate "default")"""


def _worded(schema: str, terminology: str | None) -> str:
    near = [
        _SAME.format(kind=kind)
        + ('' if terminology is None else _BELOW_AND_ABOVE.format(kind=kind, terminology=terminology))
        for kind in ('class', 'property')
    ]
    return _WORDED.format(schema=schema, near='\n    union all '.join(near))


def counts_query(schema: str, terminology: str | None) -> str:
    """How many elements stand to one in each combination of words; the names of the two schemas come quoted."""
    return _worded(schema, terminology) + _COUNTS


def page_query(schema: str, terminology: str | None, size: int) -> str:
    """A page of at most `size` elements related to one."""
    return _worded(schema, terminology) + _PAGE.format(
        schema=schema,
        order=_ORDER,
        size=size,
        class_key=_KEY.format(kind='class'),
        property_key=_KEY.format(kind='property'),
        parts=_PARTS.format(schema=schema),
    )


def groups_query(schema: str, terminology: str | None) -> str:
    """The elements related to one in groups, by component."""
    return _worded(schema, terminology) + _GROUPS.format(
        schema=schema,
        component_sides=list(_COMPONENT_SIDES),
        domain_sides=list(_DOMAIN_SIDES),
        class_key=_KEY.format(kind='class'),
        property_key=_KEY.format(kind='property'),
        parts=_PARTS.format(schema=schema),
        name='null' if terminology is None else _NAMED.format(terminology=terminology),
        shown=SHOWN,
    )
