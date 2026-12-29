# Third-party notices

BallotChain's runtime application code is original and dependency-free. The following third-party materials are referenced or included.

## Fonts

The interface loads three typefaces through **Google Fonts**:

| Family | Used for | License | Source |
|---|---|---|---|
| **Unbounded** | Display headings, brand, large numerals | SIL Open Font License 1.1 | <https://fonts.google.com/specimen/Unbounded> |
| **Plus Jakarta Sans** | Body copy and UI labels | SIL Open Font License 1.1 | <https://fonts.google.com/specimen/Plus+Jakarta+Sans> |
| **Azeret Mono** | Data, hashes, labels, audit details | SIL Open Font License 1.1 | <https://fonts.google.com/specimen/Azeret+Mono> |

The font files are **not vendored** in this repository. They are requested at view time from `fonts.googleapis.com` and `fonts.gstatic.com`; the CSS is loaded via the `<link>` tags in `index.html`. Copyright in each typeface belongs to its respective designer/foundry and is distributed under the SIL Open Font License 1.1. The OFL permits use, bundling and redistribution under its terms; this project does not sell the fonts or claim ownership.

Google Fonts terms: <https://developers.google.com/fonts/terms>. Google Fonts receives the visitor's IP address and user agent when the page is viewed. To make the deployment fully self-contained and third-party-free, remove the two font `<link>` tags in `index.html`; the CSS falls back to the system font stacks declared in `assets/styles.css` (`--display`, `--body`, `--mono`).

## Archived Flask prototype

`legacy/flask/` contains the original **Blockchain-Based Voting System** prototype by **Dhruv Bhadhotiya** ([@dhruvbhadhotiya](https://github.com/dhruvbhadhotiya)). It was cloned from the repository that this rebuild replaces and is retained for provenance. Its preserved README (`legacy/flask/README.original.md`) states that the project is licensed under the MIT License. The original commit is preserved in git history. No original author is claimed as the author of the BallotChain rebuild.

The archive references Python packages (Flask and related libraries) through `legacy/flask/requirements.txt`. Those packages are **not installed, imported or executed** by BallotChain and are not part of the deployed runtime.

## Original artwork

- The BallotChain brand mark and favicon (`assets/favicon.svg`, and the inline SVG in the topbar) are original SVG drawings created for this rebuild.
- All screens, 3D cubes, glass cards, aurora, constellation canvas, charts/bars, confetti and other visuals are original CSS, HTML, SVG or canvas. No stock photos, icon packs, chart libraries, UI kits or screenshot composites are used. The screenshots under `docs/screenshots/` are captures of the running demo generated during verification.

## Runtime and tooling

- **Runtime JavaScript dependencies:** none. The site uses only browser APIs (ES modules, Web Crypto, `<dialog>`, Canvas 2D, localStorage, Blob/downloads).
- **Build step:** none.
- **Unit tests:** Node's built-in `node:test` runner and `node:assert`; no test framework dependency.
- **Distribution:** GitHub Pages, GitHub Actions (`actions/checkout`, `actions/setup-node`, `actions/configure-pages`, `actions/upload-pages-artifact`, `actions/deploy-pages`) used only in CI; those actions are governed by their own licenses.
- **Local browser verification:** Playwright (Apache-2.0) and Google Chrome were used locally as test tooling and are not bundled or required to run or deploy the site.

## License of this rebuild

The BallotChain application, documentation, tests and original artwork are released under the [MIT License](../LICENSE) © 2026 Karan Lodhi. The archived prototype under `legacy/flask/` is the work of Dhruv Bhadhotiya and its preserved README declares the MIT License; it is retained for provenance and is not part of the live BallotChain application. Third-party fonts remain under the SIL Open Font License 1.1.
