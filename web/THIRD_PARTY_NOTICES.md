# Third-party notices

## running_page

The look of these pages (dark background, glowing route lines, per-run route cards, the yearly
contribution grid) is inspired by [yihong0618/running_page](https://github.com/yihong0618/running_page),
which is published under the MIT License. No running_page source code, styles or assets are
copied into this directory; everything here is written for Coach W. Should any running_page code
be copied in the future, its MIT copyright and permission notice must be kept with it and added
to the repository's `NOTICE`.

## Runtime dependencies

The built pages contain [Preact](https://github.com/preactjs/preact) (MIT License,
Copyright (c) 2015-present Jason Miller). Build and test tools (Vite, TypeScript, ESLint,
Vitest, Playwright, @napi-rs/canvas, jsdom) are not shipped. Exact versions are pinned in
`package-lock.json`.
