"""Public procedural grid presets generated from the existing Python implementation."""
import pixel_grid

SIZES = (16, 23, 31, 32, 64)


def preset_catalog():
    catalog = dict(masks=pixel_grid.MASKS, sizes=SIZES, effects=pixel_grid.EFFECTS,
                   palettes=pixel_grid.PALETTES, labels=pixel_grid.PALETTE_LABELS, grids={})
    row_ids = {}
    for mask in pixel_grid.MASKS:
        for effect in pixel_grid.EFFECTS:
            for size in SIZES:
                artifact = pixel_grid.render(mask, 'C01', effect, size)
                grid = []
                for pixels in artifact['pixels']:
                    row = ''.join(map(str, pixels))
                    grid.append(row_ids.setdefault(row, len(row_ids)))
                catalog['grids'][f'{mask}/{effect}/{size}'] = grid
    return list(row_ids), catalog
