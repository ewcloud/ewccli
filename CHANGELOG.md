# Changelog

All notable changes to this project are documented in this file. See
[Conventional Commits](https://conventionalcommits.org) for commit guidelines.

# [0.11.0](https://github.com/ewcloud/ewccli/compare/0.10.0...0.11.0) (2026-12-02)


### Bug Fixes

* allow more than three - for the tenant name ([#196](https://github.com/ewcloud/ewccli/issues/196)) ([8bef25b](https://github.com/ewcloud/ewccli/commit/8bef25ba5995e83cbd8a5aa19c9d8ae5d3d3aafe))
* Allow reading Item inputs from ENV VARs ([#216](https://github.com/ewcloud/ewccli/issues/216)) ([33c4ff6](https://github.com/ewcloud/ewccli/commit/33c4ff66f6eabccbab739470e7ec0297dc151d1d))
* cannot delete VM in ERROR state due to network ([#206](https://github.com/ewcloud/ewccli/issues/206)) ([e9ee7f9](https://github.com/ewcloud/ewccli/commit/e9ee7f96e9d58a3182aef6fb03ded89306f67cb2))
* do not fail prematurely, wait for sshd ([#213](https://github.com/ewcloud/ewccli/issues/213)) ([787fe8e](https://github.com/ewcloud/ewccli/commit/787fe8ee3bac808860508440ea60dab53b08a9cc))
* download with force ([#207](https://github.com/ewcloud/ewccli/issues/207)) ([0c8c9b3](https://github.com/ewcloud/ewccli/commit/0c8c9b3313b4fc0b152ca032d600bf199852f509))
* ewc infra show crashes when the VM doesn't have an image ([#211](https://github.com/ewcloud/ewccli/issues/211)) ([21bf01f](https://github.com/ewcloud/ewccli/commit/21bf01fdeeeeb07ea3941dff1b9eff1cce1cb70e))
* EWCCLI doesn't checkout the git commit corresponding to version indexed in the catalog ([#212](https://github.com/ewcloud/ewccli/issues/212)) ([cfa9f25](https://github.com/ewcloud/ewccli/commit/cfa9f25b87ab83e0b7eb9d22cbec36784f2e7506))
* external IP cannot be disabled for hub items ([#224](https://github.com/ewcloud/ewccli/issues/224)) ([f638573](https://github.com/ewcloud/ewccli/commit/f638573c5543ac9fe1a4796c2ca90af5f9cf9774))
* Floating IP not assigned in correct external network ([#204](https://github.com/ewcloud/ewccli/issues/204)) ([cd4f0a5](https://github.com/ewcloud/ewccli/commit/cd4f0a5673d5b2cec7bea5cf6ceee671262592be))
* hub deploy command can deploy item non ewccli compatible ([#203](https://github.com/ewcloud/ewccli/issues/203)) ([5880e9d](https://github.com/ewcloud/ewccli/commit/5880e9d9c98a6ff5b434d05b033d501be12ea84a))
* override default sec group of items if required by the user ([#217](https://github.com/ewcloud/ewccli/issues/217)) ([64d6b72](https://github.com/ewcloud/ewccli/commit/64d6b724bd68aefc89530aa06744bf31afae464b))
* quota exceed should be prompt before starting deployment ([#200](https://github.com/ewcloud/ewccli/issues/200)) ([f406c2d](https://github.com/ewcloud/ewccli/commit/f406c2dce9c256b5a7798db465e0b9ee3176a532))
* tests warnings and speed ([#210](https://github.com/ewcloud/ewccli/issues/210)) ([f02aed4](https://github.com/ewcloud/ewccli/commit/f02aed4a6b538565a18d7a7e0eb727418cba9be3))
* use temp profile in tests ([#214](https://github.com/ewcloud/ewccli/issues/214)) ([a2a39af](https://github.com/ewcloud/ewccli/commit/a2a39af38cda7784aed5ab8e88c37425c39f6edb))


### Features

* add ewc quota command ([#201](https://github.com/ewcloud/ewccli/issues/201)) ([c108d42](https://github.com/ewcloud/ewccli/commit/c108d4249507d03f50e5639e0d5e1c26c4f39872))
* keep login flags only in ewc login command ([#205](https://github.com/ewcloud/ewccli/issues/205)) ([5a4c193](https://github.com/ewcloud/ewccli/commit/5a4c19320301a876e0be86c68c65437f14f1744c))
* Read OpenStack flavor specification from metadata ([#209](https://github.com/ewcloud/ewccli/issues/209)) ([243886e](https://github.com/ewcloud/ewccli/commit/243886ea2e64c9c5c73b62a8e23438a2f974c3f0))


### Reverts

* Revert "ci: Provisional on-demand Terraform e2e deployment tests ([#202](https://github.com/ewcloud/ewccli/issues/202))" ([#219](https://github.com/ewcloud/ewccli/issues/219)) ([4be91f7](https://github.com/ewcloud/ewccli/commit/4be91f7494df304828d3a0835577725493cab1f4))

# [0.10.0](https://github.com/ewcloud/ewccli/compare/0.9.3...0.10.0) (2026-10-22)


### Bug Fixes

* inputs order constraint ([#195](https://github.com/ewcloud/ewccli/issues/195)) ([c1921f7](https://github.com/ewcloud/ewccli/commit/c1921f7a04448c6c278b929ebe1eb0fda297e294))
* Lower severity of logging statements printed for Items not compatible with EWCCLI ([#185](https://github.com/ewcloud/ewccli/issues/185)) ([9f2a409](https://github.com/ewcloud/ewccli/commit/9f2a4099531a972974e6a467b3c79da1afa3dbd8))


### Features

* Add python 3.14 support ([#191](https://github.com/ewcloud/ewccli/issues/191)) ([84e4023](https://github.com/ewcloud/ewccli/commit/84e4023381c477be16b890768db53fb17dc0f60b))
* allow users to customize root volume size when boot from volume is used ([#192](https://github.com/ewcloud/ewccli/issues/192)) ([d13d1b4](https://github.com/ewcloud/ewccli/commit/d13d1b4769c82c90fbd8f61b2ad470beb1fec1d7))

## [0.9.3](https://github.com/ewcloud/ewccli/compare/0.9.2...0.9.3) (2026-10-05)


### Bug Fixes

* avoid overriding profile ([#181](https://github.com/ewcloud/ewccli/issues/181)) ([810e15c](https://github.com/ewcloud/ewccli/commit/810e15c9525f1ba8d4ac6b1f9e2675f12c3b6899))
* Move hardcoded values to configuration ([#182](https://github.com/ewcloud/ewccli/issues/182)) ([cd3bd52](https://github.com/ewcloud/ewccli/commit/cd3bd5234a8679cd49d154a01366b4c6a1d5e5f2))

## [0.9.2](https://github.com/ewcloud/ewccli/compare/0.9.1...0.9.2) (2026-09-30)


### Bug Fixes

* login refactoring ([#178](https://github.com/ewcloud/ewccli/issues/178)) ([1764f67](https://github.com/ewcloud/ewccli/commit/1764f67d651876821a1bba911472658bf6fc7599))

## [0.9.1](https://github.com/ewcloud/ewccli/compare/0.9.0...0.9.1) (2026-09-03)


### Bug Fixes

* Missing username for the selected GPU image ([#169](https://github.com/ewcloud/ewccli/issues/169)) ([33a708a](https://github.com/ewcloud/ewccli/commit/33a708ae34a2fde9154377d5fce7ba248f81ebdd))

# [0.9.0](https://github.com/ewcloud/ewccli/compare/0.8.0...0.9.0) (2026-09-02)


### Features

* Enable installation on Python 3.13 ([#166](https://github.com/ewcloud/ewccli/issues/166)) ([03bbbc3](https://github.com/ewcloud/ewccli/commit/03bbbc3dfbbd3b39172c0a07fc35170a72de53e5))

# [0.8.0](https://github.com/ewcloud/ewccli/compare/0.7.1...0.8.0) (2026-08-31)


### Bug Fixes

* Replace depleted default GPU flavour on CCI1 and CCI2 regions ([#155](https://github.com/ewcloud/ewccli/issues/155)) ([bced25b](https://github.com/ewcloud/ewccli/commit/bced25b8aa2bd29c0b74473336cc3dd683d439d4))
* TypeError: option values must be strings during ewc login ([#158](https://github.com/ewcloud/ewccli/issues/158)) ([0274a31](https://github.com/ewcloud/ewccli/commit/0274a315feead80c597007fe73eb390834f6aaa7))
* Use of OpenStack clouds.yaml file ([#160](https://github.com/ewcloud/ewccli/issues/160)) ([556851a](https://github.com/ewcloud/ewccli/commit/556851ae3efdef38cf7d98ecec4dd4b02dc87adf))


### Features

* reduce ansible version to release ewccli on conda-forge ([#161](https://github.com/ewcloud/ewccli/issues/161)) ([48e5d62](https://github.com/ewcloud/ewccli/commit/48e5d6283aba4abd3533b81f77e938d9652d5c96))

## [0.7.1](https://github.com/ewcloud/ewccli/compare/0.7.0...0.7.1) (2026-08-06)


### Bug Fixes

* correct data format for external ip flag input ([#150](https://github.com/ewcloud/ewccli/issues/150)) ([822037a](https://github.com/ewcloud/ewccli/commit/822037a974472fc33d3f57bfb440fabaef2a9e33))
* Expose VM with ERROR state ([#151](https://github.com/ewcloud/ewccli/issues/151)) ([e3e1958](https://github.com/ewcloud/ewccli/commit/e3e19581c407e721d7ae0a0cd538b40dfac254c1))
* wrong datatype for ewc login flag ([#148](https://github.com/ewcloud/ewccli/issues/148)) ([91df2be](https://github.com/ewcloud/ewccli/commit/91df2bec74ff10eb7ea95ecab29bd378d2c0962a))

# [0.7.0](https://github.com/ewcloud/ewccli/compare/0.6.0...0.7.0) (2026-08-03)


### Bug Fixes

* ECMWF region names ([#141](https://github.com/ewcloud/ewccli/issues/141)) ([5358cf6](https://github.com/ewcloud/ewccli/commit/5358cf6b3b02d6b7c12626348d3b8414dcfdb0ef))
* Fix tests and external ip deletion ([#142](https://github.com/ewcloud/ewccli/issues/142)) ([560f769](https://github.com/ewcloud/ewccli/commit/560f76987dbd6f95f8d16a26652e9eb1ebef2d3f))
* GPU flavour and GPU image mismatch ([#136](https://github.com/ewcloud/ewccli/issues/136)) ([1f3d4af](https://github.com/ewcloud/ewccli/commit/1f3d4af8994525f939e7ae1cc8ecdb05e8c8d3e7))
* Release External IP when VM is deleted ([#138](https://github.com/ewcloud/ewccli/issues/138)) ([24a3513](https://github.com/ewcloud/ewccli/commit/24a35138a4c364f598a076560797ba307c86c353))


### Features

* Expose message output after ewc infra delete command ([#135](https://github.com/ewcloud/ewccli/issues/135)) ([2922164](https://github.com/ewcloud/ewccli/commit/2922164bacadd04650fa818b2c17608284c10060))
* Include links into help command ([#145](https://github.com/ewcloud/ewccli/issues/145)) ([4f70a34](https://github.com/ewcloud/ewccli/commit/4f70a34e01e882cd48eabe45b3327f23cf24a24e))
* Introduce extra volume flag for servers ([#97](https://github.com/ewcloud/ewccli/issues/97)) ([7331661](https://github.com/ewcloud/ewccli/commit/7331661ce9dfb599239061431902c2c224cf1c47))
* Show also keypair in ewc infra list command ([#134](https://github.com/ewcloud/ewccli/issues/134)) ([d6d9173](https://github.com/ewcloud/ewccli/commit/d6d9173e345ce9dd8004870b54527ed53807aafb))

# [0.6.0](https://github.com/ewcloud/ewccli/compare/0.5.1...0.6.0) (2026-06-11)


### Features

* boot from volume by default for R1 and R2 regions ([#120](https://github.com/ewcloud/ewccli/issues/120)) ([a56f569](https://github.com/ewcloud/ewccli/commit/a56f5692d5ff65087e6ca3848d2cadb78f2fa627))

## [0.5.1](https://github.com/ewcloud/ewccli/compare/0.5.0...0.5.1) (2026-06-09)


### Bug Fixes

* AttributeError: 'dict' object has no attribute 'federee' ([#119](https://github.com/ewcloud/ewccli/issues/119)) ([f9901d7](https://github.com/ewcloud/ewccli/commit/f9901d744b1d6ef110854d1973b60992aae7f94c))

# [0.5.0](https://github.com/ewcloud/ewccli/compare/0.4.0...0.5.0) (2026-06-09)


### Features

* ewc infra list show also  flavor ([#118](https://github.com/ewcloud/ewccli/issues/118)) ([287989c](https://github.com/ewcloud/ewccli/commit/287989cb29afc45861d064059e9e66f7f5d96201))

# [0.4.0](https://github.com/ewcloud/ewccli/compare/0.3.2...0.4.0) (2026-06-08)


### Bug Fixes

* Python 3.10 version support and matrix version unittesting ([#111](https://github.com/ewcloud/ewccli/issues/111)) ([c09ed2c](https://github.com/ewcloud/ewccli/commit/c09ed2cc4649a5bbab52de1a08102bbe90c2991b))


### Features

* Introduce region parameter ([#116](https://github.com/ewcloud/ewccli/issues/116)) ([70d2920](https://github.com/ewcloud/ewccli/commit/70d29204ce78c3c945063b7a93d5246ea60fc938))

# 0.3.2

### Bug Fixes
- datatype for inputs of check_ssh_keys_exist is Path not str ([#106](https://github.com/ewcloud/ewccli/pull/106)) ([26ce614](https://github.com/ewcloud/ewccli/commit/26ce6141771b4f6948bdf7afac38a56adae8dd40))

# 0.3.1

### Bug Fixes
- ewc login issue due to ssh keys handling ([#101](https://github.com/ewcloud/ewccli/pull/101)) ([938fe62](https://github.com/ewcloud/ewccli/commit/938fe62c2e3cfe04d9a9fe35253fdf6f3e53376a))
- encoded SSH keys shall not overwrite existing keys ([#94](https://github.com/ewcloud/ewccli/pull/94)) ([1a21ff6](https://github.com/ewcloud/ewccli/commit/1a21ff6df549d791b2cf3009f74ec063dd25ef2b))
- sec group from server can be empty also ([#93](https://github.com/ewcloud/ewccli/pull/93)) ([9e5cd8b](https://github.com/ewcloud/ewccli/commit/9e5cd8be3a664e5f11b617b1fe48a446fb42c0f2))
- CLI SSH inputs type ([#91](https://github.com/ewcloud/ewccli/pull/91)) ([3758fa2](https://github.com/ewcloud/ewccli/commit/3758fa2bddc89f9f5cffe6de07c21bf7ad30b2b7))
- bump requires-python to >=3.11 ([#90](https://github.com/ewcloud/ewccli/pull/90)) ([6b2363e](https://github.com/ewcloud/ewccli/commit/6b2363ec4cc82805adeb44f89aaf2cedb394cbc8))


# 0.3.0

### Features

- Introduce experimental deployment of item developed locally, not on public github yet ([#57](https://github.com/ewcloud/ewccli/pull/57)) ([216a50a](https://github.com/ewcloud/ewccli/commit/216a50a297f08e3d274d2e019a9add8fb9dfac97))
- Allow interaction with custom local catalogue for testing non published items ([#52](https://github.com/ewcloud/ewccli/pull/52)) ([ef20420](https://github.com/ewcloud/ewccli/commit/ef204201510079ae7767f693d693b2a0df96a449))
- Introduce profiles for multiple clouds ([#46](https://github.com/ewcloud/ewccli/pull/46)) ([5e94702](https://github.com/ewcloud/ewccli/commit/5e947022dba1af813c757e3c221291487d69c2d4))
- update images list ([#41](https://github.com/ewcloud/ewccli/pull/41)) ([43d2f53](https://github.com/ewcloud/ewccli/commit/43d2f53a7656dde9e095db232201550514ae3d0e))
- Introduce ewc version command ([#40](https://github.com/ewcloud/ewccli/pull/40)) ([cc162af](https://github.com/ewcloud/ewccli/commit/cc162afc3d114eabaa4faf63350490e9ec0b47e4))
- Introduce --force flag for ewc hub list command ([#39](https://github.com/ewcloud/ewccli/pull/39)) ([64a198a](https://github.com/ewcloud/ewccli/commit/64a198aa4f3def5260a02e820573d06b0265103a))


### Bug Fixes

- fix hub list ([#87](https://github.com/ewcloud/ewccli/pull/87)) ([4bd497f](https://github.com/ewcloud/ewccli/commit/4bd497fd8fa4e08f64967db161aa4218062384a6))
- configuration mismatch not returning correct value for flavor ([#86](https://github.com/ewcloud/ewccli/pull/86)) ([6d72964](https://github.com/ewcloud/ewccli/commit/6d729642c4d913de58649383289646c5677e4b00))
- variable not in context ([#85](https://github.com/ewcloud/ewccli/pull/85)) ([b087b42](https://github.com/ewcloud/ewccli/commit/b087b4276dee4c1e7b85a5338e26d1e5a21ab013))
- existing ssh keys should not be overwritten ([#83](https://github.com/ewcloud/ewccli/pull/83)) ([e45db42](https://github.com/ewcloud/ewccli/commit/e45db42662fcc89065e572ba33d348323562d33c))
- default image retrieval ([#70](https://github.com/ewcloud/ewccli/pull/70)) ([a779ffe](https://github.com/ewcloud/ewccli/commit/a779ffe97cea13e8f195da7f7a36a626c8c1aa81))
- cli should recognize empty known item-inputs passed ([#63](https://github.com/ewcloud/ewccli/pull/63)) ([8b26cbd](https://github.com/ewcloud/ewccli/commit/8b26cbdccfab850edab6e4ed15f84fd95bd61a66))
- add missing default mandatory value ([#50](https://github.com/ewcloud/ewccli/pull/50)) ([a523850](https://github.com/ewcloud/ewccli/commit/a523850fb3a29fa8a618523b83dd2f91e61e49aa))
- Respect image name input precedence over default from items file ([#49](https://github.com/ewcloud/ewccli/pull/49)) ([0f9e1b5](https://github.com/ewcloud/ewccli/commit/0f9e1b5c2f7ec057aa4341483be7f0db04a4f934))
- use federee not region for federated clouds ([#43](https://github.com/ewcloud/ewccli/pull/43)) ([fe32f34](https://github.com/ewcloud/ewccli/commit/fe32f341ef0c28c4e9005d72c375a4755b145821))


# 0.2.1

### Bug Fixes

- Fix error on the check on external IP ([#34]https://github.com/ewcloud/ewccli/pull/34) [0d4ac0e](https://github.com/ewcloud/ewccli/commit/0d4ac0ed176abe0d03c808d3caf9e2f1cab14240)
- DNS check error message and time ([#32]https://github.com/ewcloud/ewccli/pull/32) [43735ef](https://github.com/ewcloud/ewccli/commit/43735ef2d36697d5a26462a6911a3fe0c853a511)

# 0.2.0

### Features

- Use defaultSecurityGroups and checkDNS from items index [b77b43b](https://github.com/ewcloud/ewccli/commit/b77b43b3916438e476606b58b965712bc08a407d)
- Introduce checkDNS for items ([#29](https://github.com/ewcloud/ewccli/pull/29)) [7f98a6a](https://github.com/ewcloud/ewccli/commit/7f98a6ab9dcb96825f259663aac8445daaee1b1d)
- bump versions ([#26](https://github.com/ewcloud/ewccli/pull/26)) [78adb02](https://github.com/ewcloud/ewccli/commit/78adb024771c7a3bc8da83c1325c51a171259557)

### Bug Fixes
- Set DNS check to 15 minutes [9f24e2f](https://github.com/ewcloud/ewccli/commit/9f24e2f5a7584db980eb0863fc9ab57521536151)
- ewc hub list command item name should show all name always ([#25](https://github.com/ewcloud/ewccli/pull/25)) [e4869fc](https://github.com/ewcloud/ewccli/commit/e4869fcd4757910160ec68894417fae76ca622b5)


# 0.1.1 (2025-10-08)

### Bug Fixes

* Force ansible roles download when new versions exist ([#22](https://github.com/ewcloud/ewccli/pull/22)) ([#3](https://github.com/ewcloud/ewccli/issues/3)) ([9263391](https://github.com/ewcloud/ewccli/commit/92633917a71d3cf5cf6aea23f4fef83e052f3f92))
* Remove dependency not used ([#19](https://github.com/ewcloud/ewccli/pull/19)) ([#6](https://github.com/ewcloud/ewccli/issues/6)) ([d44135b](https://github.com/ewcloud/ewccli/commit/d44135bbaf8864722dc324f201d0ad4f61c5a89d))

# 0.1.0 (2025-09-12)

In this initial release, basic funcionality for ewc login, ewc hub and ewc infra command groups have been released. This is also the first release on GitHub with all public code.

### Features

* code for v0.1.0 [4c425d5](https://github.com/ewcloud/ewccli/commit/4c425d57e0d24a64161c8faddb59643107547625)
* initial files [6321a7e](https://github.com/ewcloud/ewccli/commit/6321a7e8b42e68e0b19042f42382e8ad030f469a)
