<script setup lang="ts">
defineProps<{
  title?: string
  subtitle?: string
  rows?: Array<{ k: string; v: string }>
  confirmText?: string
}>()
const open = defineModel<boolean>('open', { default: false })
defineEmits<{ confirm: [] }>()
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="mask" @click.self="open = false">
      <div class="modal">
        <div class="modal-h">
          <b>{{ title ?? '写入前确认' }}</b>
          <p>{{ subtitle ?? '这一步会修改平台数据，确认后不会自动撤销。' }}</p>
        </div>
        <div class="modal-b">
          <div class="diff">
            <div v-for="r in rows" :key="r.k" class="row">
              <span>{{ r.k }}</span><span>{{ r.v }}</span>
            </div>
          </div>
        </div>
        <div class="modal-f">
          <button class="btn" @click="open = false">取消</button>
          <button class="btn primary" @click="open = false; $emit('confirm')">
            {{ confirmText ?? '确认写入' }}
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.mask {
  position: fixed;
  inset: 0;
  background: rgba(11, 30, 51, 0.42);
  backdrop-filter: blur(2px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 99;
}
.modal {
  width: 440px;
  max-width: 92vw;
  background: #fff;
  border-radius: 16px;
  overflow: hidden;
  box-shadow: 0 40px 80px -30px rgba(11, 30, 51, 0.5);
}
.modal-h { padding: 16px 18px 12px; border-bottom: 1px solid var(--line2); }
.modal-h b { font-size: 14px; }
.modal-h p { margin: 4px 0 0; font-size: 11px; color: var(--ink3); }
.modal-b { padding: 14px 18px; }
.diff { border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
.diff .row {
  display: flex;
  padding: 8px 12px;
  border-bottom: 1px solid var(--line2);
  font-size: 11.5px;
}
.diff .row:last-child { border-bottom: none; }
.diff .row span:first-child { width: 88px; flex: 0 0 88px; color: var(--ink3); }
.diff .row span:last-child { color: var(--ink); }
.modal-f { padding: 12px 18px 16px; display: flex; gap: 8px; justify-content: flex-end; }
</style>
