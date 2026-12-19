<script setup lang="ts">
import type { Lesson } from '@/mocks'

defineProps<{ lesson: Lesson; note?: string }>()
defineEmits<{ list: []; copy: []; stats: []; sign: [] }>()
</script>

<template>
  <div class="course">
    <div class="cbar" :class="lesson.state === 'running' ? 'on' : 'idle'"></div>
    <div class="cbody">
      <div class="ctime">
        <div class="hm num">{{ lesson.start }}</div>
        <div class="idx">{{ lesson.period }}</div>
      </div>

      <div class="cmain">
        <div class="ttl">{{ lesson.course }}<span>{{ lesson.className }}</span></div>
        <div class="meta">
          <span>{{ lesson.room }}</span>
          <span>应到 <b class="num">{{ lesson.expected }}</b> 人
            <template v-if="lesson.state === 'running' || lesson.present > 0">
              · 实到 <b class="num">{{ lesson.present }}</b> 人
            </template>
            <template v-else-if="lesson.state === 'done'"> · 名单未回读</template>
          </span>
          <span v-if="note">{{ note }}</span>
        </div>
      </div>

      <div class="cops">
        <span v-if="lesson.state === 'running'" class="badge b-warn">{{ lesson.remainText }}</span>
        <span v-else-if="lesson.state === 'done'" class="badge b-idle">已结束{{ lesson.present ? '' : ' · 明细待回读' }}</span>
        <span v-else-if="lesson.state === 'failed'" class="badge b-bad">签到创建失败</span>
        <span v-else class="badge b-idle">未到点 · {{ lesson.signStart }} 自动开签</span>
        <button class="btn sm" @click="$emit('list')">看名单</button>
        <button v-if="lesson.state === 'running'" class="btn sm" @click="$emit('copy')">复制汇报</button>
        <button v-if="lesson.state === 'running'" class="btn sm primary" @click="$emit('stats')">统计考勤</button>
        <button v-else-if="lesson.state !== 'done'" class="btn sm" @click="$emit('sign')">提前建签到</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.course {
  display: flex;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: var(--r);
  box-shadow: var(--shadow);
  overflow: hidden;
  margin-bottom: 10px;
  transition: transform 0.15s, box-shadow 0.15s;
}
.course:hover {
  transform: translateY(-1px);
  box-shadow: 0 10px 26px -14px rgba(14, 27, 42, 0.24);
}
.cbar { width: 4px; flex: 0 0 4px; }
.cbar.on { background: linear-gradient(180deg, #f2a93b, #d08a1b); }
.cbar.idle { background: #c9d3de; }

.cbody {
  flex: 1;
  min-width: 0;
  padding: 14px 16px;
  display: flex;
  gap: 18px;
  align-items: center;
  flex-wrap: wrap;
}
.ctime { flex: 0 0 112px; }
.ctime .hm { font-size: 19px; font-weight: 700; letter-spacing: 0.5px; line-height: 1.2; }
.ctime .idx { font-size: 11px; color: var(--ink3); margin-top: 1px; }

.cmain { flex: 1; min-width: 190px; }
.cmain .ttl { font-size: 14px; font-weight: 700; }
.cmain .ttl span {
  font-weight: 400;
  color: var(--ink2);
  font-size: 12.5px;
  margin-left: 8px;
}
.cmain .meta {
  font-size: 11.5px;
  color: var(--ink3);
  margin-top: 4px;
  display: flex;
  gap: 14px;
  flex-wrap: wrap;
}
.cmain .meta b { color: var(--ink2); font-weight: 500; }

.cops { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }

@media (max-width: 760px) {
  .ctime { flex: 0 0 84px; }
  .cmain { min-width: 100%; }
  .cops { width: 100%; justify-content: flex-start; }
}
</style>
