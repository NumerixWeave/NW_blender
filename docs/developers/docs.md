# Build and publication

Run from the NW Blender repository root. The docs environment is independent of Blender and the VTK worker.

```sh
python3 -m venv .venv-docs
.venv-docs/bin/python -m pip install -r requirements-docs.txt
.venv-docs/bin/python -m mkdocs build --strict --clean
.venv-docs/bin/python tools/check_docs.py
.venv-docs/bin/python -m mkdocs serve --dev-addr 127.0.0.1:8000
```

On Windows, use `.venv-docs/Scripts/python.exe`. Open the local address printed by MkDocs. The static entry point is `site/index.html`. To test the exact generated files with working search, serve the directory with `python -m http.server 8001 --bind 127.0.0.1 --directory site` and open the local root.

## Where to edit

The navigation and theme live in `mkdocs.yml`. User instructions live in `docs/users/`, developer references in `docs/developers/`. The build bundles theme assets and uses system fonts. Keep site links relative so the same output can be hosted at a domain root or below a repository subpath.

## Before public hosting

Decide which tagged software version the site represents. Reconcile command names, screenshots, supported platforms and known gaps with that tag. Have the project owner review distribution rights, attribution and the intended public license for the site and its media. Verify that the generated tree contains only the intended pages, theme assets and reviewed examples.

For future deployment, a static host needs only the contents of the clean `site/` directory. For GitHub Pages, an authorized maintainer can later configure a workflow to install the pinned docs requirements, run the strict build and upload that directory as a Pages artifact. Once a public address is chosen, set `site_url` to its final project URL and retest the subpath, search, navigation, media and 404 page. Keep deployment credentials and solver datasets outside the documentation tree.
