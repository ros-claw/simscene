"""Optional still of a verified tabletop. Run in an isolated bpy interpreter."""
import argparse
import json
from pathlib import Path

import bpy
from mathutils import Vector


def aim(obj, point=(0, 0, .75)):
    obj.rotation_euler = (Vector(point) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def material(obj, rgb):
    mat = bpy.data.materials.new(obj.name + ' material')
    mat.use_nodes = True
    mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (*rgb, 1.)
    obj.data.materials.clear()
    obj.data.materials.append(mat)


def render(folder):
    checks = json.loads((folder / 'checks.json').read_text(encoding='utf8'))
    if not 1 <= len(checks['assets']) <= 8 or not all(c['satisfied'] for c in checks['relation_checks']):
        raise ValueError('Build and verify the tabletop first')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 24
    scene.cycles.use_denoising = True
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 960
    scene.render.resolution_percentage = 100
    scene.render.threads_mode = 'FIXED'
    scene.render.threads = 10
    scene.world = bpy.data.worlds.new('Soft sky')
    scene.world.use_nodes = True
    sky = scene.world.node_tree.nodes['Background']
    sky.inputs['Color'].default_value = (.95, .97, 1, 1)
    sky.inputs['Strength'].default_value = .48
    bpy.ops.wm.usd_import(filepath=str(folder / 'tabletop-preview.usda'), import_materials=True,
                          import_guide=False, import_proxy=False, import_render=True, import_visible_only=True)
    # Blender imports displayColor on the Cube without assigning a shader.
    material(scene.objects['board'], (.40, .24, .12))
    bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, .7159))
    material(bpy.context.object, (.19, .28, .32))
    bpy.ops.object.camera_add(location=(.17, -.57, 1.56))
    camera = scene.camera = bpy.context.object
    low, high = checks['bounds_m']['board']
    camera.data.lens = min(61, 22.5/max(high[0]-low[0], 1.3*(high[1]-low[1])))
    camera.data.clip_start = .005
    aim(camera, (-.005, 0, .745))
    for xyz, size, power, color in [
        ((-.4, -.24, 1.42), .56, 12, (1, .93, .82)),
        ((.32, .38, 1.1), .48, 5, (.89, .96, 1)),
    ]:
        bpy.ops.object.light_add(type='AREA', location=xyz)
        light = bpy.context.object
        light.data.size, light.data.energy, light.data.color = size, power, color
        aim(light)
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Medium High Contrast'
    scene.render.image_settings.file_format = 'JPEG'
    scene.render.image_settings.quality = 93
    scene.render.filepath = str(folder / 'preview.jpg')
    bpy.ops.render.render(write_still=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, help='Output directory from build.py')
    render(parser.parse_args().folder.resolve())
