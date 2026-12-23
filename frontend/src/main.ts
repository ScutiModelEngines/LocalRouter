import { createApp } from 'vue'
import '@fontsource-variable/inter'
import './styles/index.css'
import { apiKey } from './api/api'
import { adminApi } from './api/admin'
import App from './App.vue'
import { trackIntent } from './lib/intent'
import { createAppRouter, sessionEnded } from './router'
import { trackPlaceholders } from './ui/placeholders'
import { trackPressFocus } from './ui/press-focus'
import { trackTheme } from './ui/theme'

const api = adminApi(() => sessionEnded(router))
const router = createAppRouter(api)

trackTheme()
trackPressFocus()
trackPlaceholders()
trackIntent(router, api)
createApp(App).provide(apiKey, api).use(router).mount('#app')
