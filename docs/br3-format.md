# Bryce 3D 3.0 scene format (`.br3`)

This describes the observed **CCmF Universal Axiom Resource Composite File v5** container and Bryce 3.0 payloads. It is not a specification for `.br4`, `.br5`, or `.br7`. Container offsets below are absolute unless marked `+`, which means relative to a block's **payload**, after its 12-byte envelope. Integers are unsigned unless noted. `f32` and `f64` mean IEEE floats and doubles; `native` means the resource's byte order, not the decoder's host order.

## Reading and verification

```sh
python -m bryce_mcp.br3.dump path/to/scene.br3
python -m bryce_mcp.br3.dump --geometry path/to/scene.br3
```

The first command lists all live directory slots, class table entries, and resource instances, including object-list membership, offsets, slot IDs, reference tokens and known numeric fields. The second also prints every decoded height sample, mesh vertex, normal, UV and triangle, in stored order. `bryce_mcp.br3.container.load(path)` and `parse(bytes)` produce a `Scene`; `Scene.to_bytes()` reconstructs its original layout and `Scene.write(path)` writes it. For layout changes, use the separate relocating writer below.

`/tmp/br3-roundtrip.py` loaded the class/name tables and verified `parse(original).to_bytes() == original` for **67 files**: 18 bundled tutorial saves, 36 `.br3` files extracted from the CD's sample scenes, and 13 saves created with Bryce 3.0 in `/tmp/br3corpus` (`c00`–`c12`). No scene writes were made into the samples. Unknown data is preserved, including unused table records, after-NUL bytes, uninterpreted payloads, and bytes outside recognized blocks.

## Writer and generated scenes

`bryce_mcp.br3.writer.ContainerWriter` edits the CCmF structure without regenerating the opaque parts of the document. A same-size, unaliased slot is overwritten in place. For size changes or aliases the writer appends a new envelope and payload to EOF, switches the directory entry, and leaves the superseded bytes unreferenced. There is no known file-length field to update beyond growing the actual file. Allocation uses unused entries in the existing 128-slot pages first. On exhaustion, the writer appends and links another page, then updates the allocated directory size/count fields. A class table grows by 16 records when full, and a name table by 32. Instance records allocate consecutive primary and auxiliary slots. Tokens are fresh 8-byte-aligned nonzero values above a gap from the ordinary saved token range; the one intentional alias is when an owner and its `C3dObjList` must share a token. These allocation choices are the writer's, not a claim about Bryce's native allocator.

```python
from bryce_mcp.br3.scene import SceneEditor

scene = SceneEditor()  # bundled templates/prototypes.br3, unmodified Bryce save
scene.set_object_transform("Sphere 1", position=(30, 15, 40), size=10)
scene.clone_object("Sphere 1", "Moon 2")
scene.set_material_diffuse("Moon 2", (1, 0, 0))
scene.set_camera("director", fov_deg=45)
scene.write("new-scene.br3")
```

`SceneEditor` can also take a little-endian template path or bytes. `rename_object(name, new_name)` changes both the name table and inline name. `clone_object` copies the object, its material, known property resources and child lists (including their objects), remaps their known references, and appends the new object to the root. Its optional `material_from` names a donor object whose material branch is copied instead of the source's material. Shared textures are not copied. `delete_object` detaches the object and removes its known owned records when they are no longer shared; deletion is logical, not erasure of old payload bytes.

`set_object_transform` accepts position and local-axis size in Bryce units (a scalar size is uniform) and XYZ Euler angles in degrees. It writes both affine and property copies. Position-only edits solve for the first translation, as in `c06` → `c07`; resize/rotation preserve the composed position by adjusting the second translation. For a nested object this composition is relative to its parent. The sphere conversion is directly measured. Non-sphere size uses inferred intrinsic geometry extents (the water plane case supports intrinsic X/Z span 20; meshes and terrains have stored bounds). Resizing focused on ordinary, unsheared templates; rotation of a sheared or reflected second basis is rejected instead of silently changing it.

`set_heightfield(name, grid)` accepts a 128², 256² or 512² `uint16` NumPy grid or flat `array('H')` in stored row order. It writes native little-endian samples in the object and the identical sample values in big-endian in `HF_eHFMem`, and updates both headers. On resolution change, it scales first-map X/Z columns by `old_side/new_side` and sets X/Z bounds to `±(new_side/2 + 0.01)`, keeping the previous scene footprint. This agrees with the measured 128, 256 and 512 terrain records. Animated height-memory suffixes are preserved at the original size; changing their resolution is rejected rather than rewriting unknown keyframe data.

`set_sun_direction((x,y,z))` normalizes and patches the inline and property vector. `set_sky` takes stored values (`cloud_cover=0.5` corresponds to measured Density 20) and normalized RGB triples; it updates the matching named property and selects Custom Sky when setting base or horizon RGB. `set_camera` takes dialog position, rotation, and FOV by default; `look_at` or `scene_position=True` interprets position as the camera eye in scene coordinates instead. Both position modes use `10.24` UI units per file unit, but differ by the first-map offset. `set_material_diffuse` copies a shared material before editing, writes the inline and linked diffuse color, and makes that channel constant.

`set_material_optics` sets any of `transparency`, `reflection`, and `specular` as constant normalized channels, updating inline and existing property records. It detaches texture bindings on the overridden channels only.

The original writer was verified with five diagnostic files generated from the `c06` corpus save. The JSON builder below is the current scene-generation entry point.

| File | Changes from the `c06` corpus save |
| --- | --- |
| `test1.br3` | 256² smooth mountain; `Sphere 1` at `(30,15,40)`, size `(10,10,10)`; cloned `Moon 2` at `(-30,20,40)`, size `(10,10,10)`, diffuse `(1,0,0)`; sun normalized from `(-0.35,0.8,0.48)`; fog amount `0.1`; Perspective FOV `45°`. |
| `t_move.br3` | Only `Sphere 1` moves to `(30,15,40)`; original size, orientation, and other objects unchanged. |
| `t_clone.br3` | Only clone `Sphere 1` as `Moon 2`; it overlaps the original by design and has its own material and properties. |
| `t_hf256.br3` | Only replace `Terrain 1` with the 256² mountain; terrain and editor grid payloads are relocated. |
| `t_hf128.br3` | Only replace `Terrain 1` with the same mountain function sampled at 128²; both payload lengths and offsets are unchanged. |

The director loaded and rendered all five writer examples in Bryce 3.0. The moved sphere, red clone, replaced terrain, fog and FOV changes were visible. The combined scene changes stored fog amount only and keeps the template's zero fog thickness and unknown sky flags. `c13_fog_drag.br3` did not isolate an enable flag: its only matching numeric delta is shadow intensity `0.1` → `-0.0` at `Sky_eShadowInt +0xc0` / `C3dBaseSky +0x1a0`.

## JSON scene builder

```sh
python -m bryce_mcp.br3.build /tmp/br3out/spec_island.json /tmp/br3out/spec_island.br3
```

The Python entry point is `bryce_mcp.br3.build.build_scene(spec, out_path)`. The CLI resolves relative asset paths against the JSON file's directory; the Python API uses the current working directory. Both expand `~` in asset paths. The source is `templates/prototypes.br3`, the unmodified Bryce 3.0 save `c14_all_prims.br3`. Every requested object is cloned, even if its name and attributes match the prototype. The original twelve objects are removed, and the newly cloned root objects follow the spec order. Document cameras and the sky remain; the ground is present only if an object requests it.

| Spec type | Bryce prototype |
| --- | --- |
| `ground`, `water`, `clouds` | `Plane 1`, `Plane 2` (LowSmogg), `Plane 3` (Stormy19) |
| `terrain`, `sphere`, `cube`, `cylinder`, `cone`, `pyramid`, `torus` | Corresponding Bryce `… 1` object |
| `rock`, `mesh` | `Stone 1`; `mesh` additionally replaces its geometry from the required `obj` path |
| `square` | `2D Face 1` |

Each object may supply `name`, `position`, `size`, `rotation_deg`, and `color`. Defaults retain the prototype transform and material; absent names are numbered by type. Position and local-axis size are XYZ triples in Bryce UI units, Euler angles are degrees, and colors are normalized RGB triples. Plane size uses zero on its degenerate Y axis. To infer extents, the writer projects the intrinsic shape bounds through the first affine before sizing the second basis. The sphere is calibrated; other primitives use inferred bounds. Cube/Pyramid have first-map scale 2 and are modeled with intrinsic half-extents 0.5. Torus has first-map scale 0.25 and a quarter turn about X, so its thin axis shifts from raw Y to world Z before any additional rotation. Square bounds and the exact relation of non-sphere sizes to the Attributes dialog still need measurements.

`transparency`, `reflection`, and `specular` are optional per-object material strengths in `[0,1]`. Zero transparency means opaque; one means fully transmitting before reflection or other shading. Setting transparency sets the transmission tint to neutral white, or black at zero. Specular changes highlight strength, not the exponent or highlight color.

An object with a textured prototype, including `mesh` and `rock` (Stone 1), keeps its original material unless the spec supplies `color`, `transparency`, `reflection`, or `specular`. Any material override replaces the whole textured material with an independent copy of Sphere 1's plain material before applying the requested values. Colored `ground`, `clouds`, and `square` use that same plain material. Geometry is unchanged by the material choice.

Styled `water` defaults to blue-green RGB `(0.06, 0.22, 0.30)`, zero transparency, reflection `0.4`, and specular `0.25` except where the spec overrides them. Unstyled water retains LowSmogg.

Terrain data optionally comes from an 8- or 16-bit single-channel PNG `heightmap` or a rectangular `heights` array of integers in `[0,65535]`. PNGs default to 256²; inline squares already sized 128, 256 or 512 keep their resolution, and other arrays default to 256². Optional `resolution` is 128, 256, or 512. The builder expands 8-bit `[0,255]` to `[0,65535]`, uses bilinear resampling without reducing to 8 bits, and keeps image/array row order without a flip. No source images are embedded.

OBJ geometry preserves XYZ and face winding, fan-triangulates polygons, supports positive and negative indices, normalizes authored normals, and uses flat face normals for missing corners. Optional UVs keep authored values (including V); corners missing UVs in otherwise textured triangles use `(0,0)`. Bounds and array counts are recomputed. Coordinates are not recentered, so a requested position places the OBJ origin, not the center of its bounds. OBJ MTL files and textures are not imported; Bryce uses the clone's material, with optional `color`. The builder writes face flags `1` for normals and `3` for normals plus UVs, following the observed mesh records.

`sky.cloud_cover` is the displayed density (`0..100`, divided by 40); `sky.haze` and `sky.fog.amount`/`thickness` use stored scalar units. `sky.base_rgb`, `sky.horizon_rgb` and `sky.fog.rgb` are normalized colors. Setting a base or horizon color selects Custom Sky, so the palette's chosen colors are used instead of Soft Sky's automatic colors. Haze, clouds, and viewing direction still affect the rendered pixels. Sun direction can be entered directly, or as azimuth measured from `+Z` toward `+X`, with positive elevation toward `+Y`. This is the builder's angular convention, not a mapping to Bryce's graphical sun control.

`camera` edits both Director, the active render view in the prototype document, and Perspective. Use `position` for the scene-space eye in UI units, and either `rotation_deg` or `look_at`. The builder preserves each camera's first affine map and subtracts its rotated translation from the second map's position, so both cameras reach the requested eye even though the position in their dialogs can differ. If `position` is omitted, each camera keeps its own eye. With local `+Z` forward, `look_at` uses yaw `atan2(dx,dz)` and pitch `atan2(-dy,hypot(dx,dz))`, with zero bank. The camera-only `t_cam.br3` changes only Director: eye `(0,64,-144)`, target `(0,8,0)`, original FOV. Perspective, objects, and environment are untouched.

JSON `fov_deg` is the **horizontal** angle. For the prototype's 480×360 render, the builder uses the empirical conversion `tan(native/2) = (316/240) tan(horizontal/2)`. `SceneEditor.set_camera(fov_deg=…)` still takes the native Bryce dialog angle. Omitting FOV preserves the template lens. The empirical conversion is calibrated only for this canvas.

The three generated spec files and outputs live in `/tmp/br3out/`: `spec_island` places LowSmogg water, a 256² alpine-valley terrain, and a Bryce rock under a low sunset; `spec_prims` places six differently colored primitives across the ground at requested size `(20,20,20)`; `spec_mesh` places the 2,562-vertex, 5,120-face `boulder_a.obj` on a ground plane below a Stormy19 cloud plane. Their original Perspective-only versions loaded and rendered in Bryce, including the imported mesh, but framed the scene from the unchanged Director. The regenerated files edit both cameras; the saved affine eye and heading match the spec numerically.

## CCmF container (big-endian)

| Absolute offset | Contents |
| --- | --- |
| `0x000` | ASCII `CCmF - Universal - Axiom - AGP - Composite File Management System (Universal)`, credits Andrea Pessino, December 1995 `(vers. 5)`. Banner region ends at `0x200`. |
| `0x200` | ASCII `Resource Composite File\0`. |
| `0x248`, `0x254` | Observed `0x01000000`; exact semantics unknown. |
| `0x24c` | Sum of directory page payload sizes, excluding envelopes; capacity times 12. |
| `0x250` | First directory page offset, observed `0x290`. |
| `0x260` | Directory capacity, including reserved and unused slots. |
| `0x264` | Number of live slots, including allocated empty slots and slots 0–15. |
| `0x268` | Slots per directory page, observed `0x80`. |

Both pages and data blocks begin with `>III`: total block length including the envelope, payload length, next block offset (`0` at end). The directory is a linked chain. Each page contains 128 `>III` entries of **flags, length, offset**, starting at `page + 12`. Thus apparent length-first tuples beginning at `0x360` are not the true record alignment: slot 16 starts at `0x35c`. `offset` points to the **envelope**, not the payload. Both length and offset are zero for empty slots. All live slots examined had flags `0x01000000` and all remaining slots were zero. Data block envelopes had a zero next-block offset; chained data blocks have not been observed.

In `Terrain1.br3` the directory has 144 live slots and 256 slots of capacity, with pages at `0x290` and `0x6b3c`. The class table is slot 16, length `0x400`, envelope `0x3189c`, payload `0x318a8`. The first instance payload in slot 20 has envelope `0x8f4`, payload `0x900` and the string `high cloud texture` at `0x908`. Tables live near EOF and object records need not be adjacent in logical slot order; files with more directory pages interleave them with data.

### Class table, name tables and resource IDs

Slots 16/17 are the class table and its 32-byte header. Each class record is 32 bytes: `+0x00` NUL-terminated class name in a 16-byte field, `+0x10` BE name-list slot ID, `+0x14` BE list-header slot ID, `+0x18..0x1f` opaque. A table's header consists of eight BE `u32`s: record size, allocated record count, name field width, used record count, then four opaque words (zero in observed headers). The class table uses record size 32 and name width 16. For `Terrain1.br3`, slot 17 contains `(32,32,16,21,0,0,0,0)`.

A per-class list uses 60-byte records, width 32. Each instance record contains `+0x00` BE reference token, `+0x04` BE primary slot ID, `+0x08` BE auxiliary slot ID, `+0x0c` name in a 32-byte field, and 16 remaining opaque bytes. Only the header's used count determines how many records to visit. Names stop at the first NUL; bytes after that are sometimes nonzero and should not be interpreted or discarded. The first texture class in `Terrain1.br3` refers to slots 18/19; its `high cloud texture` row contains `(0x012eb7b4, 20, 21)` and its low-cloud row `(0x01420574, 22, 23)`.

Primary and auxiliary slot IDs are consecutive in the observed corpus. The auxiliary slot is usually empty. Two exceptions: `brycedocset` uses the auxiliary slot for a 416-byte settings block and no primary payload, and `C3dCImage` has both a primary `rle2` payload and an 80-byte auxiliary header starting `imge` / `iv32`. In `RenderTut.br3`, instance `stripes` at slots 136/137 has a 10,304-byte primary block and the auxiliary header contains `160`, `640`, `160` at `+0x0c`, `+0x10`, `+0x14` (likely dimensions/row metadata; codec not established). These are examples of why treating the directory as fixed four-entry object groups loses information.

### Byte order and references inside the container

Ordinary payloads examined use these starts:

| First eight bytes | Numeric order observed |
| --- | --- |
| `01000000 01000000` | Little-endian (the Windows controlled corpus and most tutorials). |
| `00000000 00000001` | Big-endian (ordinary object payloads in many CD scenes). |
| `00000001 00000000` | Big-endian (many property and list records in the same CD scenes). |

A little-endian tag such as `esab` therefore reads `base`; `xtrb` reads `brtx`; `dlfh` reads `hfld`. Names remain byte strings. Several named parent resources repeat their name at payload `+0x08`. The word in the name record is **not** a file offset and is **not** the slot ID. Parent objects, child lists and property-bearing objects store that same word in their **native** order. For `c04_water.br3`, water plane slot 340 refers to material slot 328 at `+0x118`; payload bytes `10 2a 62 01` are the native representation of material token `0x01622a10`. The same token can name records of different classes, notably an object and its child list. Match by token *and* expected class.

## Scene membership and primitive kinds

`C3dRootObjList` and `C3dObjList` contain a native `u32` count at `+0x08`, followed at `+0x0c` by 16-byte rows: native FourCC family, FourCC kind, reference token, extra word. Length is `12 + 16 * count`. The extra word is usually zero but sometimes equals an object token; its semantics are not established. A child list can use its owner's token as its own name-table token; in `Light_Completed.br3`, `Light House Group` (`C3dGroupType`, slot 246) and its five-entry `C3dObjList` (slot 372) both have token `0x00b09410`. Child lists occur for mesh and other owners too.

| Family | Kinds and class names |
| --- | --- |
| `camr` | `base` → `C3dBaseCamera` |
| `3dob` | `cone` → `C3dCone`; `cube` → `C3dCube`; `cylr` → `C3dCylinder`; `grou` → `C3dGroupType`; `hfld` → `C3dHeightField`; `path` → `C3dPath`; `plne` → `C3dPlane`; `pyra` → `C3dPyramid`; `slab` → `C3dSlab`; `sphr` → `C3dSphere`; `sqre` → `C3dSquare`; `tmsh` → `C3dTriMeshType2`; `toru` → `C3dTorusType` |
| `lght` | `cone`, `cube`, `sphr` → `C3dConeLight`, `C3dCubeLight`, `C3dSphereLight` |

`c01_empty.br3`'s raw root list contains 16 camera records (`perspective`, six orthographic views, `director` and `dot0`–`dot7`) plus `Plane 1`. The controlled additions append one 16-byte root row per visible object: `hfld` slot 308 (`Terrain 1`), `sphr` slot 324 (`Sphere 1`), then another `plne` slot 340 (`Plane 2`, later `Lake`). The 640-byte ground, water and cloud candidates all use the same `plne` / `C3dPlane` geometry. No distinct extra water or cloud object tag was observed. The controlled water's material refers to `LowSmogg20`; the unrelated `c00` plane refers to a material with `Athmospher1` texture. The controlled evidence distinguishes the plane appearances by material, not by subtype ID.

Cubes, cylinders, cones, spheres, pyramids, slabs, squares and planes use the same observed 640-byte base object form. `C3dGroupType` is 644 bytes. `C3dTorusType` is 668 bytes, with minor and major radius as doubles at `+0x284`, `+0x28c`, and corresponding `Tor_eMinorRad` and `Tor_eMajorRad` tokens at `+0x294`, `+0x298`. Three linked examples have radii `(0.18,3.82)`, `(0.56,3.44)` and `(1,3)` both inline and in their property resources.

## Object transforms

| Payload offset | Type | Meaning |
| --- | --- | --- |
| `+0x114` | native FourCC | `base` in ordinary primitives, terrain and mesh; some group/camera variants omit it. |
| `+0x118` | native `u32` | Material token (`C3dBaseMaterial`), if nonzero. |
| `+0x11c` | native `12*f64` | First affine map: three XYZ basis columns followed by a translation XYZ. |
| `+0x17c` | native `12*f64` | Second affine, same order. |
| `+0x1ec..0x1fc` | native `5*u32` | Tokens for `Obj_ePosition`, `Obj_eOrient`, `Obj_eScale`, `Obj_eShear`, `Obj_eOrigin`. |

For each affine `A`, `apply_A(p) = X*p.x + Y*p.y + Z*p.z + t`, where `X,Y,Z` are the stored basis columns. On the controlled sphere, world position is `apply_second(apply_first((0,0,0)))` times `10.24`. Local-axis size is `20.48 * length(second column_i)` for that sphere; its first basis is identity. For a general object these positions are relative to its parent before composing any group transforms, and UI notions of origin and measured size need not match either stored translation.

| Controlled edit | Evidence (sphere slot 324) |
| --- | --- |
| `c06`: default visible position `(0,10.24,0)`, size `(20.48,20.48,20.48)` | Both matrices have identity bases; translations `(0,0,0)` and `(0,1,0)`. |
| `c07`: set visible position `(11,22,33)` | First translation changes to `(1.07421875,1.1484375,3.22265625)`; second translation stays `(0,1,0)`. The UI's separate Origin readout did not change. |
| `c08`: set size `(17,29,43)` | Second basis is diagonal `(0.830078125,1.416015625,2.099609375)`, second translation becomes approximately `(0.182533264,0.522232056,-3.543663025)`, keeping composed position fixed. |
| `c09`: set rotation `(10°,20°,30°)` | Second basis columns are `(0.675515645,0.390009153,-0.283903447)`, `(-0.624419872,1.249724575,0.231059645)`, `(0.794749003,0.037852423,1.943013315)`. This is `Rz(30) Ry(20) Rx(10) diag(scale)` with column vectors. The linked `Obj_eOrient` quaternion is `(-0.038134576,-0.189307863,-0.239298344,0.951548522)`, opposite vector-part sign to the conventional column-vector rotation quaternion in this example. |

For `c04` → `c05`, changing water plane visible Y `40.97` → `3.5` changes first translation Y at `+0x16c` from zero to `-3.6590651`; second Y remains `4.0008619`. `(4.0008619 - 3.6590651)*10.24 ≈ 3.5`. The name changes in the table and payload, not the root-list kind or token. The first water basis X/Z lengths are `0.4`, supporting a distinct intrinsic scale from the sphere; the generic plane size conversion has not been isolated.

Linked position/origin/scale/shear values start at `+0xc0` (`3*f64`); orientation starts there with `4*f64` (XYZW quaternion). In the controlled files, `Obj_eOrigin` matches first translation and `Obj_ePosition` matches second translation. The position/origin blocks also have three doubles at `+0xd8`; the default `(0,-0.0078125,0)` is not the object position and its meaning is unknown. Treat the linked records and inline copies as separate serialized values; animation records may not have byte-identical inline and property values.

## Heightfields

`C3dHeightField` uses the base object transform. It includes clip min/max as `f64`s at `+0x2d0`, `+0x2d8`, and native reference tokens for `HF_eGradShift`, `HF_eHFMem`, `HF_eClipMin`, `HF_eClipMax` at `+0x2f0`, `+0x2f4`, `+0x2fc`, `+0x300`. `HF_eClipMin`/Max duplicate the clips at `+0xc0`. The observed default clip pair is about `(-0.00001,1.00001)`.

| Payload offset | Type | Meaning |
| --- | --- | --- |
| `+0x2e0` | native `u32` | Square-grid side `N` (128, 256 or 512 observed). |
| `+0x2e4` | native `u32` | Unknown; zero in measured examples. |
| `+0x2e8` | native `u32` | `0` for raw, FourCC `rle_` for run-length encoding. |
| `+0x2ec` | native `u32` | Encoded byte length for RLE, zero for raw. |
| `+0x384` | grid data | Raw: `N*N` unsigned 16-bit samples in native order. RLE: pairs `>HH` (`run_count`, `sample`), **always big-endian** even in a little-endian payload. Sum of counts must be `N*N`; trailing zero-count pairs are permitted. |

`Terrain1.br3` `UTOPIA` slot 134 is 131,972 bytes with a 256×256 native little-endian grid, ranging 0–26,888. `c02_terrain.br3` `Terrain 1` slot 308 is 33,668 bytes with a 128×128 little-endian grid, ranging 0–65,533. `City Desert Dusk Landing.br3` `Terrain 7` is a 256×256 native big-endian raw grid. In `Light_Completed.br3` `Terrain 1` slot 168 is a 256² RLE grid; the stream starts `17 4d 00 00 00 01 00 1b` (5,965 zeroes, one sample 27) and expands to 65,536 values. `light house base` in the same file expands to 262,144 samples. The compact blanket grid in `AnimateCamera.br3` encodes 65,536 samples in just 1,684 bytes; its matched camera-after save has the same height range. `Et eggs.br3` has the big-endian payload/RLE combination.

`HF_eHFMem` separately stores a native `u32` byte length at `+0xc0`, side `N` at `+0xcc`, and its first **big-endian** raw `N*N` `u16` grid at `+0xd0`. This corrects the initial native-order interpretation: in Windows `c02` and `c06` every one of the 16,384 editor samples equals the corresponding inline little-endian terrain sample after byte swapping. Reading the editor bytes as LE instead gives implausibly rough adjacent heights (mean consecutive difference `21,160.63` vs. `774.18` in `c02`). Mac `Lava lake.br3` also uses BE samples in the editor grid. Some sample scenes contain much more data after this first grid (`Et eggs.br3`: 655,808 bytes for a 256² grid resource); that suffix has not been decoded. World/editor row direction and the brush/gradient-to-height transformation have not been isolated.

## Imported triangle meshes

`C3dTriMeshType2` uses the base object transform. The following layout accounts for every byte beyond `+0x35c` in the observed version-2 mesh records. Native-endian header:

| Payload offset | Type | Meaning |
| --- | --- | --- |
| `+0x280` | `u32` | Version 2. |
| `+0x284..0x290` | `4*u32` | Vertex, normal, triangle, UV counts, in that order. |
| `+0x294`, `+0x2ac` | `3*f64` each | Mesh-local lower and upper bound XYZ. |
| `+0x35c` | arrays | Vertices `3*f64` each, normals `3*f64` each, UVs `2*f32` each, then 76 bytes per triangle. |

A 76-byte triangle contains `+0x00` three `u32` vertex indices, `+0x0c` three `u32` normal indices, `+0x18` three `u32` UV-or-color words, `+0x24` three `f64` face normal components, and `+0x3c` four `u32` words of uncertain meaning. Index arrays are zero-based. The `+0x18` words index UVs when present, are `0xffffffff` for the untextured Stone 1, but hold non-index values in meshes without a UV array such as `dock world 4.br3`; some are consistent with packed color but the flags/channel layout are unknown. Do not globally treat those words as UV indices.

Examples: `Asteroid Cloud.br3` Stone 1 has 73 vertices, 426 normals, 0 UVs, 142 triangles. Its first triangle uses vertices `(0,1,13)`, normal indices `(0,1,2)` and UV-or-color words all `0xffffffff`. `Skeleton Dream.br3` Left Shoulder has 134 vertices, 139 normals, 177 UVs, 261 triangles, and first triangle uses `(0,1,2)` for all three index triplets. `dock world 4.br3` Mesh 0001 has 2,640 vertices, no normals or UVs, and 5,476 triangles; its first `+0x18` triplet is `eab2b2b2 ffcccccc ffbbbbbb`. These CD meshes are big-endian. The later Bryce Windows prototype `c14_all_prims.br3` contains little-endian Stone 1 (385 vertices, 446 normals, 766 faces, no UVs), confirming the same mesh layout with native LE order.

With normal and UV indices in `Skeleton Dream.br3` and `statue.br3`, the triangle tail is `(0,0,0,3)`; with normal indices and no UVs the CD rocks use `(0,0,0,1)`. Windows Stone 1 uses `(2,2,2,1)` and its middle triplet is not a UV index. This supports interpreting the low bit of the final word as use of corner normals, and the next as use of UV indices. The first three words' full meaning remains unknown.

## Sky, fog, sunlight, camera, and materials

The following inline offsets were correlated against resource class names/reference tokens and matching numeric bytes. Controlled edits provide stronger evidence than identical defaults; the UI's slider conversions and meaning of flags not specified here are unknown. For scalar sky and camera properties read `f64` at `+0xc0`; sky and sun color properties read `3*f32` there. The first word in a native reference table may be zero if the file has no linked property record; inline values are still present in older saves.

### `C3dBaseSky` (1,344 bytes)

| Field(s) | Inline native offset(s) |
| --- | --- |
| Sky level; cumulus and cirrus RGB | `+0x110`; `+0x118`, `+0x124` |
| Cloud cover, amplitude, frequency | `+0x140`, `+0x148`, `+0x150` |
| Base, horizon, dome, default RGB | `+0x170`, `+0x17c`, `+0x188`, `+0x194` |
| Shadow intensity, ambient RGB and intensity | `+0x1a0`, `+0x1a8`, `+0x1b4` |
| Haze RGB and amount | `+0x1bc`, `+0x1c8` |
| Fog RGB, thickness, amount | `+0x1d0`, `+0x1dc`, `+0x1e4` |
| High/low cloud texture tokens | `+0x1f4`, `+0x1f8` |
| Sky property tokens | `+0x1fc..0x2a4`, including cloud cover `+0x210`, haze amount `+0x23c`, fog RGB/thickness/amount `+0x240/+0x244/+0x248` |
| Moon phase angle, ES, TA, hardness | `+0x2a8`, `+0x2b0`, `+0x2b8`, `+0x2c0` |
| Max illumination scale, `LinkColBl`, `LinkValBl` | `+0x2d0`, `+0x2d8`, `+0x2e0` |
| Primary and secondary ring width | `+0x2f0`, `+0x2f8` |
| Rainbow visibility, primary and secondary width | `+0x308`, `+0x310`, `+0x318` |
| Visible air density, wind direction/speed/turbulence | `+0x340`, `+0x348`, `+0x350`, `+0x358` |

`c10` → `c11` set Cloud Cover Density 20 → 65: `Sky_eCover` slot 38 at `+0xc0` and inline at `+0x140` both change `0.5` → `1.625`, consistent with dividing the display value by 40. The default fog values in the controlled new file are zero. The `AnimateCamera` before/after pair has fog thickness `0.1445` and amount `0.04` at both endpoints, independently of its camera change. The `c00` save described as having preset 2 clicked has the same measured numeric sky and sun values as `c01`; it is not evidence for any particular preset ID or change in sky state.

Mode-only saves of the same scene (`c14` Soft Sky → `c16` Custom Sky → `c17` Atmosphere Off) give `+0x10c` values `0x3e000283` → `0x3e000289` → `0x3e000280`, with identical inline and linked colors. The writer selects Custom Sky by changing only the low nibble to `9`. Before this fix, `island3.br3` already held its requested base and horizon RGB in both copies, and both linked records were 204 bytes with no animation suffix; the ignored color was a sky-mode issue. The *Bryce 3D User Guide*, pp. 134–135, identifies Custom Sky's Sky Color as the main color independent of sun position and notes interactions of Horizon Color with haze and low clouds. Dome Color is a separate wash (p. 145); neither `DomeC` nor `DefaultC` is overwritten when setting base or horizon color.

### `C3dSunLight` (896 bytes)

Disc and halo RGB are at `+0x344`, `+0x350`; the direction vector `3*f64` is at `+0x35c`; tokens for these three fields are at `+0x374`, `+0x378`, `+0x37c`. The vector is also stored as `3*f64` at `SunL_eSunVctr +0xc0`. `c09` → `c10` changes the displayed X input 74 → 12; both copies of the normalized stored vector change from approximately `(0.742781,0.557086,-0.371391)` to `(0.178135,0.816452,-0.549249)`. The Y/Z components scale as part of normalization. In the next cloud-only save the linked sun vector and sky moon fields drift slightly (`c11` sun ≈ `(0.172025,0.819647,-0.546431)`), so save/dialog side effects cannot be used to label every byte difference as a cloud control.

### `C3dBaseCamera` (808 bytes)

The two affine maps and transform references are at the same offsets as base objects. Inline crane angles are `3*f64` at `+0x284`; bank and FOV are doubles at `+0x2cc`, `+0x2d4` in radians; pan X/Y are `+0x2ec`, `+0x2f4`, zoom X/Y are `+0x2fc`, `+0x304`. Links at `+0x30c..0x324` are to `Cam_eCraOrient`, `Cam_eBank` **or** `Cam_eCorpOrient`, `Cam_eFOV`, `Cam_ePanX`, `Cam_ePanY`, `Cam_eZoomX`, `Cam_eZoomY` respectively. Crane angles and the optional corporate orientation quaternion have `3*f64` and `4*f64` forms at their own records' `+0xc0`.

`c11` → `c12` sets Director FOV 60° → 35°: inline `+0x2d4` in Director slot 236 changes from `1.0471973419189453` to `0.6108652551968892` radians; Perspective stays at 60°. `c14` → `c15` sets Director's GUI Position to `(0,50,-204)`, Rotate to `(10,0,0)`, and FOV to 49°. The second translation at `+0x1c4` becomes `(0,4.8828125,-19.921875)`, i.e. dialog Position / `10.24`. The first affine remains identity with translation `(0,3,-14.1421)` despite the displayed Origin `(0,0,0)`. The camera eye is the composition of the maps, not the Position shown in the dialog.

`c14`'s displayed rotation Y `-45°` is crane Y `-0.7853981633973`; `c15`'s displayed rotation X `10°` is crane X `0.1745329251994`. The unbanked second basis is `Ry(yaw) Rx(pitch)`: in `c15` its local `+Z` column is `(0,-0.17364817766689788,0.9848077530122138)`, so positive pitch aims downward. The orthographic presets independently show that local `+Z` points into the scene. The edited FOVs at 35° and 49° equal the displayed degrees times `float32(pi)/180`; the latter stores `0.855211357275645`. `c15`'s bank is `-0.0`; the mapping for nonzero UI roll is not controlled.

The writer reproduces the complete `c15` Director record except for the sign bit of one zero in its basis at `+0x193`. All five transform links and seven camera links in Director are zero in both saves. Perspective has linked Position, Origin, Crane, Bank, FOV, pan and zoom properties; their data from `+0xc0` is identical between `c14` and `c15` despite reference token churn. The builder keeps the edited Perspective property copies equal to its inline values. The `brycedocset` payload is identical in the control pair, which did not switch the active view; it does not identify which field selects Director.

The camera calibration did not require changing those affine maps. The discriminant `/tmp/cal_disc.json` places red markers at `X=±40, Z=-100` and blue markers at `X=±80, Z=+100`, with the eye at `Z=-300`. The near and far pairs aligned in X on both renders, ruling out the proposed 50-unit forward eye shift. At native 60° the pairs were about 217.5 px apart, rather than the 166.3 px expected for a horizontal 60°. At native 71.64° they were 177 px apart. For the near pair, `f = span × 200/80` gives focal lengths of 543.75 and 442.5 px, and `f × tan(native/2)` gives effective half-lengths of 313.9 and 319.4 px. The builder uses 316 px as the empirical half-length, instead of the exact 300 px geometric half-diagonal. The remaining spread is not modeled; no empirical eye offset is applied.

In the tutorial `CameraScene` pair, Director crane/translation change from `(+0.035,-0.855398,0)` / `(1.786398,1.285451,0.613153)` to `(0,-0.523599,0)` / `(2.34375,1.464844,-0.976562)`. In the `AnimateCamera` pair, Perspective crane/translation change while the Director values stay the same.

### `C3dBaseMaterial` (976 bytes)

| Field | Inline offset and type |
| --- | --- |
| Diffuse, ambient, specular, transparency RGB | `+0x12c`, `+0x164`, `+0x19c`, `+0x20c`, each `3*f32` |
| Specular exponent channels | `+0x1d4`, `3*f32` |
| Diffuse, ambient, specular, transparency, reflection, bump, metallic, HT density | `+0x244`, `+0x26c`, `+0x294`, `+0x2bc`, `+0x2e4`, `+0x30c`, `+0x334`, `+0x35c`, each `f32` |
| Volume RGB | `+0x368`, `3*f32` |
| Refraction, HT edge, sharpness, quality | `+0x374`, `+0x378`, `+0x37c`, `+0x380`, each `f32` |
| Property tokens | `+0x384..0x3cc` |

`Mat_e*` channel records generally carry their numeric values at `+0xdc`; volume RGB and refraction/HT edge/sharpness/quality use `+0xc0`. Marker `brtx` followed by a token can link an individual channel to a `C3dTexture`; `c04` water material slot 328 contains `brtx` markers at `+0x110`, `+0x148`, `+0x2a0` and all three following tokens match `LowSmogg20` slot 326. `pctx` is another observed marker but its picture linkage is not fully established. Procedural texture internals and blending math are not decoded.

Diffuse color uses `Mat_eDiffuseC` (`+0x12c`, link `+0x384`); optics overrides are `Mat_eSpecular` (`+0x294`, link `+0x3a0`), `Mat_eTrans` (`+0x2bc`, link `+0x3a4`), `Mat_eReflect` (`+0x2e4`, link `+0x3a8`), and transmission RGB `Mat_eTransC` (`+0x20c`, link `+0x394`). The inline channel source block starts `0x1c` bytes after an RGB value or `0x0c` after a scalar. It holds three FourCC/token pairs and a source selector. Sphere and Cube have zero-filled diffuse source blocks at `+0x148..0x163`; LowSmogg has a `brtx`/token pair at `+0x148` and selector `0x10000000` at `+0x160`. Tutorial materials also use two/three texture pairs with selectors `2`/`4`, respectively. A constant override clears this entire block when texture-bound; the root texture at `+0x110`, other channels, and animation suffixes are preserved. The `c14` Stormy19 cloud has linked optics tracks; LowSmogg has none. The director verified that the explicit zero-transparency override hides the visible terrain floor in `cal_water_optics`.

Zeroing the LowSmogg diffuse source alone left the material in `island4.br3` flat white with no visible reflection even though its diffuse RGB and reflection scalar were correct in the file. LowSmogg still used material flags `0x00010048` and a root texture reference at `+0x110`; the plain Sphere/Cube material has flags `0x00010000` and no root texture reference. The director confirmed that using the complete plain material restored both color and reflection in `t_water_const` and the island. The builder detects `brtx`/`pctx` references in the root and channel source blocks and uses the complete plain material for any styled object backed by such a prototype. This also handles Stone 1's blue marble texture, which persisted with a diffuse-only override.

The tutorial `AnimateMat` before/after pair has matching base `Mat_eAmbient` (about `0.19000003`), `Mat_eSpecular` (`0.25`), and `Mat_eHTDensity` (about `0.9`) values at `+0xdc`, but those resource sizes grow from 232 to 316 bytes and acquire suffix records. This establishes animation data is distinct from those first scalar values, not its exact keyframe format.

## Still unknown or not established

- Meanings of unused header/envelope bits and words, allocator behavior for larger/new resources, exact token allocation rules, encoding of non-ASCII names, and whether every nonzero opaque byte must be copied for compatibility beyond round-tripping.
- Bryce object/material/sky flags, document settings and render options, animation tracks and duplicate-field precedence, procedural texture formats, embedded image codec and camera projection modes beyond the measured fields.
- Exact terrain grid orientation in editor/world axes, gradients and derived height samples; the extra arrays in animated `HF_eHFMem`; details of mesh per-corner colors/flags and triangle tail words.
- Generic conversion from all stored object transforms to UI position, origin and extents (controlled sphere and water cases establish specific conversions only); group-space composition; nonzero camera roll, active-view selection, and environment control mappings beyond the edits measured.
- Original scenes round-trip losslessly. The director verified the five original writer examples, the JSON builder scenes, the calibrated camera, terrain placement, and the opacity override in Bryce. The visual orientation of imported UVs and the exact size of every primitive remain unmeasured.
