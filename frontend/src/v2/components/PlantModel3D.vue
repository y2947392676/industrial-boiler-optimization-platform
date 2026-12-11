<script setup lang="ts">
// On-demand 3D viewer of the Blender plant scene sized to the source's boiler count. Three.js is only loaded
// after the operator asks for it, and everything is disposed when the component unmounts.
import { onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { sceneUrl } from '../plant-scenes'

const props = defineProps<{ focus?: number | null; count: number }>()
const { t } = useI18n()
const status = ref<'idle' | 'loading' | 'ready' | 'failed'>('idle')
const host = ref<HTMLDivElement | null>(null)
let stop: (() => void) | undefined

async function load() {
  if (!host.value || status.value === 'loading') return
  status.value = 'loading'
  try {
    const THREE = await import('three')
    const { GLTFLoader } = await import('three/addons/loaders/GLTFLoader.js')
    const { OrbitControls } = await import('three/addons/controls/OrbitControls.js')
    const gltf = await new GLTFLoader().loadAsync(sceneUrl(props.count))
    const el = host.value
    if (!el) return
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    el.appendChild(renderer.domElement)
    const scene = new THREE.Scene()
    scene.add(new THREE.HemisphereLight(0xffffff, 0x30343a, 2.2))
    const sun = new THREE.DirectionalLight(0xffffff, 1.6); sun.position.set(30, 50, 20); scene.add(sun)
    scene.add(gltf.scene)
    const box = new THREE.Box3().setFromObject(gltf.scene), size = box.getSize(new THREE.Vector3()), centre = box.getCenter(new THREE.Vector3())
    const target = props.focus !== null && props.focus !== undefined ? gltf.scene.getObjectByName('boiler-' + props.focus) : undefined
    const camera = new THREE.PerspectiveCamera(40, 1, 0.5, 2000)
    const controls = new OrbitControls(camera, renderer.domElement)
    const look = target ? new THREE.Box3().setFromObject(target).getCenter(new THREE.Vector3()) : centre
    const distance = target ? size.length() * 0.45 : size.length() * 0.95
    camera.position.copy(look).add(new THREE.Vector3(1, 0.8, 1).normalize().multiplyScalar(distance))
    controls.target.copy(look); controls.enableDamping = true; controls.update()
    const resize = () => { const w = el.clientWidth, h = el.clientHeight; renderer.setSize(w, h); camera.aspect = w / Math.max(h, 1); camera.updateProjectionMatrix() }
    const observer = new ResizeObserver(resize); observer.observe(el); resize()
    let frame = 0
    const tick = () => { frame = requestAnimationFrame(tick); controls.update(); renderer.render(scene, camera) }
    tick()
    stop = () => {
      cancelAnimationFrame(frame); observer.disconnect(); controls.dispose()
      gltf.scene.traverse(o => { const mesh = o as InstanceType<typeof THREE.Mesh>; mesh.geometry?.dispose(); [mesh.material].flat().forEach(m => (m as { dispose?: () => void })?.dispose?.()) })
      renderer.dispose(); renderer.domElement.remove()
    }
    status.value = 'ready'
  } catch { status.value = 'failed' }
}
onUnmounted(() => stop?.())
</script>

<template>
  <section class="panel" data-v2-model3d>
    <div class="panel-head">
      <h2>{{ t('plant.view3d') }}</h2>
      <button v-if="status === 'idle' || status === 'failed'" type="button" class="btn" @click="load">{{ t('plant.load3d') }}</button>
    </div>
    <div ref="host" class="viewport" :class="{ on: status === 'ready' || status === 'loading' }" :aria-busy="status === 'loading'">
      <p v-if="status === 'loading'" class="meta overlay" role="status">{{ t('plant.loading3d') }}</p>
    </div>
    <p v-if="status === 'failed'" class="panel-body meta warn" role="status">{{ t('plant.failed3d') }}</p>
    <p class="panel-body meta">{{ t('plant.hint3d') }}</p>
  </section>
</template>

<style scoped>
.viewport { position: relative; height: 0; background: var(--surface-2); }
.viewport.on { height: min(420px, 60vh); }
.viewport :deep(canvas) { display: block; touch-action: none; }
.overlay { position: absolute; inset: 0; display: grid; place-items: center; }
.warn { color: var(--alarm-medium); }
</style>
