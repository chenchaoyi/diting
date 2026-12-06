## ADDED Requirements

### Requirement: Passive LAN device classification SHALL recognize common consumer and OEM IP-camera vendors
`src/diting/lan_classify.py` SHALL classify hosts whose `vendor_raw` matches known IP-camera brands or camera SoC OUI registrants (`hikvision`, `dahua`, `axis communications`, `tapo`, `imou`, `reolink`, `ezviz`, `amcrest`, `uniview`, `xiongmai`, `wyze`, `eufy`, `foscam`, `arlo`, `ring`, `blink`, `xiaoyi`, `yi technology`, `hisilicon`, `ingenic`) as `"camera"` purely from already-populated `LANHost` fields with zero extra I/O.

#### Scenario: Consumer OEM camera vendor classified passively
- **WHEN** a `LANHost` has `vendor_raw="Hangzhou Xiongmai Technology Co., Ltd."` or `vendor_raw="Wyze Labs Inc"`
- **THEN** `classify(host)` returns `"camera"`
