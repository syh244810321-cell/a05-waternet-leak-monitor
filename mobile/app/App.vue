<script>
	import { request } from './common/api.js'

	let presenceTimer = null
	function pulsePresence() {
		if (!uni.getStorageSync('access_token')) return
		request('/api/auth/presence', { method: 'POST' }).catch(() => {})
	}
	function startPresence() {
		if (presenceTimer) return
		pulsePresence()
		presenceTimer = setInterval(pulsePresence, 20000)
	}
	function stopPresence() {
		if (!presenceTimer) return
		clearInterval(presenceTimer)
		presenceTimer = null
	}

	export default {
		onLaunch: function() {
			console.log('App Launch')
			startPresence()
		},
		onShow: function() {
			console.log('App Show')
			startPresence()
		},
		onHide: function() {
			console.log('App Hide')
			stopPresence()
		}
	}
</script>

<style>
	/* 引入 FontAwesome 字体图标（路径已改为 /static 绝对路径） */
	@import './static/fontawesome/css/all.min.css';

	/* ===== 全局基础样式（暖米 + 柿子橙品牌） ===== */
	page {
		background-color: #F7F2EA;
		color: #2A241D;
		font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
		font-size: 28rpx;
		line-height: 1.6;
	}

	/* FontAwesome 图标统一垂直对齐 */
	.fas, .far, .fab {
		display: inline-block;
		line-height: 1;
	}

	/* 顶部状态栏占位兜底，避免 sbHeight 为 0 时与系统时间重叠 */
	.status-spacer {
		min-height: 44rpx;
	}
</style>
