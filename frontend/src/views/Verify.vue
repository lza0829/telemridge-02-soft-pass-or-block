<template>
  <div>
    <div class="page-head">
      <div>
        <h1>对读脊</h1>
        <p>投影文案与水位读实测同屏对读。</p>
      </div>
      <button class="secondary" @click="load">刷新</button>
    </div>
    <div class="panel" v-if="data">
      <p><strong>投影</strong></p>
      <p class="mono">{{ data.projection?.projection }}</p>
      <p style="margin-top: 1rem"><strong>水位实测</strong></p>
      <p class="mono">
        深度={{ data.watermark.depth }} / 上限={{ data.watermark.buffer_cap }} · 软={{
          data.watermark.soft_water
        }}
        · 硬={{ data.watermark.hard_water }} · 软听={{ data.watermark.soft_mode }} · 背压={{
          data.watermark.backpressure
        }}
      </p>
      <p v-if="data.last_soft_verdict" style="margin-top: 0.5rem">
        <strong>最近软裁</strong>：
        <span class="tag" :class="data.last_soft_verdict.ok ? 'ok' : 'bad'">
          {{ data.last_soft_verdict.verdict }}（{{ data.last_soft_verdict.payload }}，深度
          {{ data.last_soft_verdict.depth_before }}→{{ data.last_soft_verdict.depth_after }}）
        </span>
      </p>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { api } from "../api";
const data = ref(null);
async function load() {
  data.value = await api.get("/对读脊");
}
onMounted(load);
</script>
