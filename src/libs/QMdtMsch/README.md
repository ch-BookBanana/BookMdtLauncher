# QMdtMsch

内置的 Mindustry 蓝图（`.msch`）读写与预览库。

## 数据层

```python
from src.libs.QMdtMsch import QMdtMsch

schem = QMdtMsch("example.msch")
print(schem.name(), schem.width, schem.height)
for tile in schem.tiles:
    print(tile.block, tile.x, tile.y, tile.rotation, tile.config)
```

也支持 base64：

```python
schem = QMdtMsch("msch...")
text = schem.to_base64()
```

写入：

```python
schem.write_file("out.msch")
```

配置对象会解析成 `ContentRef` / `Point` / `PointArray` / `Vec2` /
`BuildingRef` / `TeamRef` / `NamedRef`，以及普通 `int/float/str/bool/list`
/`bytes`。未知 TypeIO 类型会抛 `MschError`，不会静默错位。

覆盖范围对应 `Schematics.java` 的 version 0/1；`contentMap` 标签只保留在
`tags` 里，不做跨版本内容映射。

## 渲染层

```python
from src.libs.QMdtMsch import RenderOptions

schem.save_image(
    "preview.png",
    RenderOptions(assets_root=r"C:\...\Mindustry-master\core"),
)
```

## Qt 控件

```python
from PySide6.QtWidgets import QVBoxLayout, QWidget
from src.libs.QMdtMsch import QMdtMschWidget

box = QWidget()
layout = QVBoxLayout(box)
view = QMdtMschWidget("example.msch", box)
layout.addWidget(view)
```

`QMdtMschWidget` 会按控件大小等比缩放，不拉伸；也支持：

```python
view.setSchematic(QMdtMsch("another.msch"))
view.setPath("third.msch")
view.setRenderOptions(RenderOptions(assets_root=...))
view.clear()
```

拖入 `.msch` 文件也会自动加载。

控件还暴露渲染尺寸相关值：

```python
print(view.gridWidth, view.gridHeight)      # 蓝图格数
print(view.imageWidth, view.imageHeight)    # 渲染图原始像素
print(view.tileSize, view.padding)          # 每格像素 / 总留白
print(view.displayScale)                    # 当前控件内缩放比例
print(view.displayWidth, view.displayHeight)
print(view.renderRect)                      # 实际绘制区域 QRectF
print(view.ready, view.sourcePath)
```

也可以改：

```python
view.setTileSize(48)
view.setPadding(4)
```

`view.metadata` 会返回 name/width/height/tiles/labels/source 的字典。

渲染规则参考 `Schematics.getBuffer()`：

- 每格 32px；
- 总留白 2 格（左右/上下各 1 格，等价 `Schematics.padding = 2`）；
- 背景使用 `assets/sprites/schematic-background.png` 平铺；
- 按 `schematic.tiles` 原始顺序画方块，不重排；
- Mindustry 的 `(0,0)` 在左下角，渲染时会翻转 y 轴；
- Stile 的 x/y 是方块锚点：
  - footprint 从 `x - (size-1)//2` 到 `x + size//2`；
  - 2x2 锚点就是左下角；
  - 3x3 锚点是中心；
  - 4x4 左下角要减 1；
- 只有源码 `icons()` 明确包含的层（如钻头 rotator/top）才叠加；
- 缺贴图时画带方块名的占位块。

素材来自 Mindustry 源码的：

```text
core/assets-raw/sprites/blocks/
```

默认只使用内置图集，不会去父级目录或游戏目录找 `mdt.jar`。
确实需要外部图集时，显式传入：

```python
RenderOptions(atlas=r"...\mdt.jar")
```

### 内置完整图集

`QMdtMsch/assets/sprites/` 已内置最新 Mindustry `core/assets-raw/sprites`
打包出的图集：

```text
sprites.aatls
sprites.png / sprites2.png / sprites3.png / sprites4.png / sprites5.png
schematic-background.png
```

约 1.8MB，包含 2208 个 region。它是内置库自己的资源，不依赖运行目录
里的游戏或父级 `mdt.jar`。

不传 `assets_root` 时会尝试从当前目录及父目录寻找
`Mindustry-master/core`、`项目/Mindustry-master/core`，也可用环境变量
`QMdtMsch_ASSETS` / `MINDUSTRY_ASSETS` 指定。

## 限制

这是预览渲染，不是完整游戏渲染器：

- 传送带连接、炮塔炮管、桥/管道 tiling 等 block 专用 drawer 是近似；
- team 颜色使用预生成的 `-team-sharded` 图集，不做运行时调色；
- 不处理动画、发光和完整的图标合成；
- mod 方块需要把 mod 贴图加入素材目录；
- 不支持 `contentMap` 的旧版内容 id 重映射。
