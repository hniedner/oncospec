"""Read an NCIt release's `subset_cumulative_history_<v>.zip` into history rows (not built yet: #40)."""

MAX_HISTORY_BYTES = 64 * 1024 * 1024
"""The most bytes of the history member read; past it the build fails, whatever the zip's header claims."""
