<template>
  <div>
    <div class="page-head">
      <div>
        <h1>策略页</h1>
        <p>缓冲上限、软硬水位、补传窗秒、冻结总开关。</p>
      </div>
      <button class="secondary" @click="load">刷新</button>
    </div>
    <div class="panel" v-if="form">
      <div class="row">
        <label>缓冲上限<input v-model.number="form.buffer_cap" type="number" /></label>
        <label>软水位<input v-model.number="form.soft_water" type="number" /></label>
        <label>硬水位<input v-model.number="form.hard_water" type="number" /></label>
        <label
          >软位听法
          <select v-model="form.soft_mode">
            <option>仅告警</option>
            <option>即挡</option>
          </select>
        </label>
        <label>补传窗秒<input v-model.number="form.replay_window_sec" type="number" /></label>
        <label
          >冻结
          <select v-model="form.frozen">
            <option>否</option>
            <option>是</option>
          </select>
        </label>
        <button @click="save">保存策略</button>
      </div>
      <p class="msg">
        过软未过硬时：听「仅告警」则软告只作旁读、本笔仍入缓；听「即挡」则本笔不得入缓、深度不升。
        硬水位之上仍由背压骨裁决，两套开关互不改写。
      </p>
      <p class="msg" :class="{ err }">{{ msg }}</p>
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";
import { api } from "../api";
const form = reactive({});
const msg = ref("");
const err = ref(false);
async function load() {
  Object.assign(form, await api.get("/策略页"));
}
async function save() {
  err.value = false;
  try {
    Object.assign(
      form,
      await api.post("/策略页", {
        buffer_cap: form.buffer_cap,
        soft_water: form.soft_water,
        hard_water: form.hard_water,
        soft_mode: form.soft_mode,
        replay_window_sec: form.replay_window_sec,
        frozen: form.frozen,
      })
    );
    msg.value = "策略已保存";
  } catch (e) {
    err.value = true;
    msg.value = String(e.message || e);
  }
}
onMounted(load);
</script>
