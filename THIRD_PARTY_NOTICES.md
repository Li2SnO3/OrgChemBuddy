# Third-party notices / 第三方说明

OrgChemBuddy 的 **源代码与本团队原创文档** 采用 MIT 许可证（见 `LICENSE`）。
以下组件、数据与素材不属于 MIT 许可证的授权范围，分别遵循其原有版权与许可：

## 1. SimpRetro4Learn / Retro-Learn

完整路线补全与章节引擎依赖北京大学 Retro-Learn / SimpRetro4Learn 的工作。
该上游仓库当前未附许可证，因此本仓库**不分发**其代码与数据，只提供获取脚本：

```powershell
.\scripts\fetch-simp-retro.ps1
```

上游：<https://github.com/wzhstat/SimpRetro4Learn>

使用或再分发前请自行向上游确认授权。

## 2. Microsoft WebView2 SDK

`desktop-src/lib/` 中的 `Microsoft.Web.WebView2.Core.dll`、`Microsoft.Web.WebView2.WinForms.dll`、`WebView2Loader.dll` 为 Microsoft WebView2 SDK 运行时组件，遵循 Microsoft 的许可条款，仅作为桌面应用运行依赖分发，未作修改。

## 3. pypdf

`retro-agent/vendor/pypdf/` 为 pypdf 的精简 vendored 副本，遵循 BSD-3-Clause 许可证，版权归 pypdf 作者所有。

## 4. Python 依赖

`retro-agent/requirements.txt` 中的 FastAPI、uvicorn、pydantic、RDKit、openai、Pillow、pypdf 等依赖遵循各自许可证；本仓库仅声明依赖，不包含其源码（pypdf 除外）。

## 5. 机理图库 / 教学素材

`retro-agent/mechanism_library/` 中的机理示意图和部分教材/教学截图用于非商业教学演示，版权归原出处或原权利人所有，**不包含在 MIT 授权范围内**。

如果你认为某张图片或某段素材侵犯了你的权利，请开 Issue 或联系维护者，我们会核实后删除或补充署名。

## 6. 字体与演示素材

`docs/` 与 `retro-agent/static/` 中如包含第三方字体、演示模板或图片，其权利归原权利人所有；MIT 仅覆盖本团队编写的代码与文字。
