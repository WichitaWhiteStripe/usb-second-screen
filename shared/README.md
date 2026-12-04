# shared/ 两端共用的协议样例

`protocol-v2-vectors.json`：合法消息样例（数组）。`hex` 是整条消息（含 5 字节头）；`fields` 是解码后应得的字段。
`protocol-v2-malformed.json`：非法内容样例，`expect` 恒为 `reject`，两端的解码器都必须拒绝（抛错）。
`decoder` 指明用哪个解码器：ack、cursor、hello、bye、measure、luma、readback、config、frame 喂 `payload_hex`（只有内容，不含 5 字节头）；reader 喂整段字节流给 MessageReader。

约定：

- 所有多字节字段大端；u16、u32 字段样例里有最高位为 1 的值（epoch 32769、seq 2147483649），按无符号解。
- hex 字符串字段：sps、pps、nals（列表）、damage、pixels（回传的 NV12 像素）；其余字符串（如 bye 的 text）是普通 UTF-8 文本。
- 整数都小于 2^53，JSON 数字不会丢精度。
- hello 样例必须按解码后的字段比较，不能比字节（各语言 JSON 键序、\uXXXX 转义不同）。
- 光标 x、y 为单精度浮点，样例取 0.25、0.5、0.75 等能精确表示的值。
- `reader` 条目的 payload_hex 是整段字节流，含消息头。
