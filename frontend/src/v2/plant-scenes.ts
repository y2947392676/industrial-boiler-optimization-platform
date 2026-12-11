/**
 * Blender-built plant scenes, one per boiler count (frontend/src/v2/assets/plant/<count>/, see tools/blender/build_plant.py).
 * The 3D shows as many boilers as the data source has, so no empty boiler is drawn.
 */
export type Pipe = { id: string; system: string; radius: number; boiler: number | null; points: number[][] }

const SCENES = import.meta.glob('./assets/plant/*/plant-scene.glb', { query: '?url', import: 'default', eager: true }) as Record<string, string>
const PIPES = import.meta.glob('./assets/plant/*/pipes.json', { import: 'default' }) as Record<string, () => Promise<{ pipes: Pipe[] }>>
const countOf = (path: string) => Number(path.split('/').at(-2))

/** Boiler counts that have a built scene, ascending. */
export const SCENE_COUNTS = Object.keys(SCENES).map(countOf).sort((a, b) => a - b)
export const MAX_SCENE_BOILERS = SCENE_COUNTS[SCENE_COUNTS.length - 1] ?? 1

/** Scene size for a source with `boilers` bound boiler assets: at least one, at most the largest built scene. */
export function sceneCount(boilers: number) {
  return SCENE_COUNTS.find(count => count >= Math.max(1, boilers)) ?? MAX_SCENE_BOILERS
}
export function sceneUrl(count: number) {
  return SCENES[`./assets/plant/${count}/plant-scene.glb`]
}
export async function scenePipes(count: number): Promise<Pipe[]> {
  const load = PIPES[`./assets/plant/${count}/pipes.json`]
  return load ? (await load()).pipes : []
}
