-- Schema from the 0.2.0 macOS app's bundled manager.
CREATE TABLE jobs (
    id TEXT PRIMARY KEY, name TEXT, start INTEGER, end INTEGER, state TEXT, error TEXT,
    mode TEXT NOT NULL DEFAULT 'full', priority INTEGER NOT NULL DEFAULT 0,
    frame_step INTEGER NOT NULL DEFAULT 1, output_format TEXT NOT NULL DEFAULT 'PNG',
    blender_version TEXT NOT NULL DEFAULT ''
);
