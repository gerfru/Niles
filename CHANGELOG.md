# Changelog

## [0.2.20](https://github.com/gerfru/Niles/compare/niles-core-v0.2.19...niles-core-v0.2.20) (2027-01-02)


### Features

* **chat:** show what Niles is doing while an answer is pending ([#72](https://github.com/gerfru/Niles/issues/72)) ([ed0e36d](https://github.com/gerfru/Niles/commit/ed0e36d6f080650d29b55354a94626e186f4bf93))
* **eval:** add weather and web search tasks ([#53](https://github.com/gerfru/Niles/issues/53)) ([523e162](https://github.com/gerfru/Niles/commit/523e16218d4b248a5ec3bf5792b5c7e9f5d990d8))
* **eval:** answer customer questions per ability, with live progress ([#58](https://github.com/gerfru/Niles/issues/58)) ([c9fbbc0](https://github.com/gerfru/Niles/commit/c9fbbc00af8624c6de30cf01b9dd4c88151561c7))
* **eval:** check the answers of read tasks ([#52](https://github.com/gerfru/Niles/issues/52)) ([e8dd34c](https://github.com/gerfru/Niles/commit/e8dd34c93bc6c4af7a7ce180244ff5a626efd5f7))
* **eval:** close remaining gaps in coverage, quick selection and report ([#57](https://github.com/gerfru/Niles/issues/57)) ([927b4e2](https://github.com/gerfru/Niles/commit/927b4e256a33d0563d6af26d074199141ae0bffe))
* **eval:** compare across product versions and search a realistic wiki ([#60](https://github.com/gerfru/Niles/issues/60)) ([e02632e](https://github.com/gerfru/Niles/commit/e02632e346caccf065acdd1c9059ff61a6c2faf5))
* **eval:** narrow comparison locks and keep retired cases listed ([#50](https://github.com/gerfru/Niles/issues/50)) ([5604e13](https://github.com/gerfru/Niles/commit/5604e1378ed0703638488c48d9442b73918f0c54))
* **eval:** P7-Holdout als Regressionsbasis integrieren und offene Aufgaben bündeln ([#28](https://github.com/gerfru/Niles/issues/28)) ([0d1eb5a](https://github.com/gerfru/Niles/commit/0d1eb5aa08af4ca23700f81a8872fd63e10e6271))
* **eval:** plain-language summary and acceptance evidence ([#56](https://github.com/gerfru/Niles/issues/56)) ([de811e6](https://github.com/gerfru/Niles/commit/de811e6bed96df925e7a2590255ca15bbfcef084))
* **eval:** report verified core results in Markdown across compatible revisions ([#37](https://github.com/gerfru/Niles/issues/37)) ([#45](https://github.com/gerfru/Niles/issues/45)) ([4a6e85d](https://github.com/gerfru/Niles/commit/4a6e85dc4be501be57edf536ff00474d0c9010fc))
* **eval:** verify the stored result of write tasks ([#49](https://github.com/gerfru/Niles/issues/49)) ([f41e182](https://github.com/gerfru/Niles/commit/f41e182d1caa800416c0de17acfd0b6dad1901f9))
* Outline-Übersichten verbessern, Gemma 4 12B als Standard setzen und Evaluation erweitern ([#27](https://github.com/gerfru/Niles/issues/27)) ([703c39e](https://github.com/gerfru/Niles/commit/703c39e5caa52c888139b45f69f955af757314e4))
* **outline:** answer questions about the chapters of a page ([#65](https://github.com/gerfru/Niles/issues/65)) ([dd76a95](https://github.com/gerfru/Niles/commit/dd76a953f1d920849b2d68f547ae98a3c94d1512))
* **outline:** Persönliche Wissenssuche mit lokalen Vektoren und geprüften Quellen ([#23](https://github.com/gerfru/Niles/issues/23)) ([1d08924](https://github.com/gerfru/Niles/commit/1d0892483bdcc81982081ac116e2fec345b037cb))
* **web:** confirm web access outside the request ([#63](https://github.com/gerfru/Niles/issues/63)) ([3d3df44](https://github.com/gerfru/Niles/commit/3d3df44a91ed38f2cf6196ba960747bdd61fecf4))


### Bug Fixes

* **actions:** refuse invalid task and event values before confirmation ([#64](https://github.com/gerfru/Niles/issues/64)) ([405c4fe](https://github.com/gerfru/Niles/commit/405c4fe63f736d53f70967fa63224fabc182d93e))
* **calendar:** bound recurrence expansion and handle cancellations ([#8](https://github.com/gerfru/Niles/issues/8)) ([d1ea860](https://github.com/gerfru/Niles/commit/d1ea86094a1e96e7e4bdd0e6da509725523c4fe2))
* **calendar:** complete multi-day events and keyword search ([#71](https://github.com/gerfru/Niles/issues/71)) ([ac261fe](https://github.com/gerfru/Niles/commit/ac261fe9699166d7379f2c2616f980c5e75c287e))
* **calendar:** find events that are still running on the requested day ([#70](https://github.com/gerfru/Niles/issues/70)) ([01a91d0](https://github.com/gerfru/Niles/commit/01a91d04dd26e598bfa076a9280f0a069a1b05d5))
* **calendar:** preserve events on partial ICS sync and explain exceptions ([#21](https://github.com/gerfru/Niles/issues/21)) ([d195bd3](https://github.com/gerfru/Niles/commit/d195bd3b3731ef84841ab9af1e63b330f2c54f06))
* **calendar:** scope event identity and snapshot writes to each source ([#7](https://github.com/gerfru/Niles/issues/7)) ([c3e583e](https://github.com/gerfru/Niles/commit/c3e583ed00f88fdc0f764adba1575d2b9bc2d749))
* **calendar:** serialize source refreshes and reconcile ICS snapshots ([#9](https://github.com/gerfru/Niles/issues/9)) ([07829f5](https://github.com/gerfru/Niles/commit/07829f5a362ca4d8dec32678e5a06644e30ea275))
* **contacts:** import organization cards and distinguish partial CardDAV sync ([#22](https://github.com/gerfru/Niles/issues/22)) ([cbfd9b8](https://github.com/gerfru/Niles/commit/cbfd9b8de565bf45ba4b08eb74b7bc7e052c7164))
* **eval:** pin Python 3.14 for uv ([#48](https://github.com/gerfru/Niles/issues/48)) ([e017061](https://github.com/gerfru/Niles/commit/e01706179574306f7c6b5ace7338e03196ee7110))
* **eval:** reject swapped, outdated and invented answers ([#55](https://github.com/gerfru/Niles/issues/55)) ([1baa969](https://github.com/gerfru/Niles/commit/1baa9691b2bc80d5a7ee40ad85dea491469f7301))
* **messages:** report a lost reply as unclear instead of failed ([#68](https://github.com/gerfru/Niles/issues/68)) ([a90a73e](https://github.com/gerfru/Niles/commit/a90a73ecf4d99fef7eedca12bae9f1d8ca0ba622))
* **messages:** show the recipient and ask when several contacts match ([#62](https://github.com/gerfru/Niles/issues/62)) ([4a81fab](https://github.com/gerfru/Niles/commit/4a81faba06d6d67e896428774aaf4605c6b9e424))
* **notion:** reconcile confirmed removals and refresh changed page paths ([#13](https://github.com/gerfru/Niles/issues/13)) ([66d9c78](https://github.com/gerfru/Niles/commit/66d9c78f49e64f18528a105d39716e3e8df840e2))
* **outline:** keep the cited lines of an answer ([#66](https://github.com/gerfru/Niles/issues/66)) ([3e16185](https://github.com/gerfru/Niles/commit/3e161856b1aea3efcd9565e94995a82d1314daee))
* **rag:** bound chunks and atomically replace versioned embeddings ([#15](https://github.com/gerfru/Niles/issues/15)) ([0326477](https://github.com/gerfru/Niles/commit/032647756e7ba4bc7c61b516191be86224c42d2a))
* **rag:** complete explicit rebuilds and remove unused aiofiles dependency ([#17](https://github.com/gerfru/Niles/issues/17)) ([36d8b2a](https://github.com/gerfru/Niles/commit/36d8b2a656a77acc0ce83e28dfff72eaa7ec4fa6))
* **rag:** refocus Notion answers and improve evaluation infrastructure ([#19](https://github.com/gerfru/Niles/issues/19)) ([5872caf](https://github.com/gerfru/Niles/commit/5872caf0bc1e236b07b5304f75710fe75a0526ce))
* **sync:** reject incomplete CalDAV and CardDAV refreshes ([#11](https://github.com/gerfru/Niles/issues/11)) ([a6049ff](https://github.com/gerfru/Niles/commit/a6049ffa2e2ec52e0991e4291da32e71edcba920))
* **whatsapp:** answer only in the user's own chat ([#61](https://github.com/gerfru/Niles/issues/61)) ([3102fbe](https://github.com/gerfru/Niles/commit/3102fbec028999d6ae6cf9a381fc859cc6e871c4))


### Code Refactoring

* **agent:** use one tool loop for every channel ([#67](https://github.com/gerfru/Niles/issues/67)) ([462075a](https://github.com/gerfru/Niles/commit/462075a634af246a8b2bbd801ffca2d8489092d7))


### Documentation

* add Niles Simplification shortcuts to AGENTS.md ([#44](https://github.com/gerfru/Niles/issues/44)) ([2d2e15b](https://github.com/gerfru/Niles/commit/2d2e15b3075247fcadb76139d0e435c097ce87e5))
* add short evaluation commands to AGENTS.md ([#36](https://github.com/gerfru/Niles/issues/36)) ([421fdb4](https://github.com/gerfru/Niles/commit/421fdb4a6d9b4c3324cd189f74126b82fefb6f56))
* document Niles simplification decisions and chat handoff ([#35](https://github.com/gerfru/Niles/issues/35)) ([88e754a](https://github.com/gerfru/Niles/commit/88e754ab5f353206d4a81d2598dc5e1e07f80786))


### Miscellaneous

* **eval:** remove finished Outline and routing experiments ([#54](https://github.com/gerfru/Niles/issues/54)) ([0678621](https://github.com/gerfru/Niles/commit/0678621a5eb825a87ca57c56ed9b13c51b46e127))
* **eval:** remove the duplicate golden-set gate ([#51](https://github.com/gerfru/Niles/issues/51)) ([387bf52](https://github.com/gerfru/Niles/commit/387bf52b7516464ffe3cf4477cc47c1b7361aa08))


### Tests

* **eval:** add follow-ups, "only" questions and wiki choice ([#69](https://github.com/gerfru/Niles/issues/69)) ([dc8a49b](https://github.com/gerfru/Niles/commit/dc8a49b888a0b2a306cb6a208f948f8b84206bef))

## [0.2.19](https://github.com/gerfru/Niles/compare/niles-core-v0.2.18...niles-core-v0.2.19) (2026-12-23)


### Bug Fixes

* Admin-Fehler begrenzen, WhatsApp-Logs bereinigen und CodeQL-Hinweise bearbeiten ([#6](https://github.com/gerfru/Niles/issues/6)) ([6886b3f](https://github.com/gerfru/Niles/commit/6886b3f1c363653cb733a0be7d63ecc5ba6a8c44))
* keep the uv lockfile in sync with Python releases ([#5](https://github.com/gerfru/Niles/issues/5)) ([73aca4d](https://github.com/gerfru/Niles/commit/73aca4d334a553323aa3eca3903dd9178efb9d02))


### CI/CD

* use a repository-scoped GitHub App for Release Please ([#3](https://github.com/gerfru/Niles/issues/3)) ([fa62a7b](https://github.com/gerfru/Niles/commit/fa62a7b95dbc61ad4642a62981e271ed89c8c2eb))

## [0.2.18](https://github.com/gerfru/Niles/compare/niles-core-v0.2.17...niles-core-v0.2.18) (2026-12-23)


### Bug Fixes

* WhatsApp-Webhooks migrieren, Briefings und Deployment korrigieren ([#1](https://github.com/gerfru/Niles/issues/1)) ([1099e5a](https://github.com/gerfru/Niles/commit/1099e5a0685b0008d00fdef65f25213705f9a108))

## Changelog

This changelog starts with the Niles 0.2.17 source snapshot.
