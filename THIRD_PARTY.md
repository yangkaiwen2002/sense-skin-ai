# Artwork attribution

The compact URL catalog in `frontend/src/utils/skinImages.json` is derived from the public [ByMykel/CSGO-API catalog](https://github.com/ByMykel/CSGO-API) (`public/api/en/skins.json`, accessed 2026-10-09). The catalog project uses the MIT license. Images are loaded directly from Valve's Steam CDN; artwork and game trademarks belong to their respective owners. No artwork is bundled in this repository.

Mappings preserve the legacy demo's English market-name associations. Demo labels are not an authoritative item catalog. Missing matches (including the legacy “AWP | 超导体” entry) deliberately show an unavailable-image placeholder. Art depicts a finish, not a specific float or pattern. The design is independently implemented; no BUFF or Youpin assets or code are included.

## BUFF 商品标识

[Timofey Ivanenko / cs2-marketplace-mapping](https://github.com/TimofeyIvanenko/cs2-marketplace-mapping/tree/3cb00209d07a12101a928f000bb84ef3f2e6c54c) 的 [MIT 许可](docs/licenses/buff-mapping-MIT.txt) 适用于提取的候选编号。只保留与本地目录英文全名完全匹配且无冲突的编号，另保留原有两条手工映射。映射不包含行情，也不代表平台授权或报价可用性。版本、输入摘要和生成时间见 `backend/data/buff-mappings.json`。
