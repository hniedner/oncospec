import { configure } from '@testing-library/svelte';

// How long a test waits for what the page shows soon: one second, the default, is too short on a busy computer.
configure({ asyncUtilTimeout: 4000 });
