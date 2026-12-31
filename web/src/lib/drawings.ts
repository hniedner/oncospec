// What draws with SvelteKG comes in one script. Were it cut in two with a shared part, a part that failed once would stay
// failed in Safari, and "Try again" would do nothing until the page is loaded anew (browser/graph.spec.ts).
export { default as ConceptGraph } from './ConceptGraph.svelte';
export { default as GroupsDrawing } from './GroupsDrawing.svelte';
