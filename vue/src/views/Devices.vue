<script setup>
    import { ref, computed, onMounted, watch } from 'vue'
    import DeviceToolbar from '@/components/DeviceToolbar.vue'
    import DeviceDetails from '@/components/DeviceDetails.vue'
    import { useSettings } from '@/settingsStore.js'
    import OS2IoTService from '@/backendService.js'
    import { formatTimeAgo, timeAgoHours, sortGroups, toStringOrNull } from '../helper'

    const currentView = ref('lokation') // 'lokation' or 'model'
    const deviceToolbar = ref(null)
    const deviceDetails = ref(null)
    const selectedDevice = ref({})

    const { state } = useSettings()

    const devices = ref([])
    const deviceStorageKey = 'iot-prototype-dashboard:devices'
    const layoutCookieKey = 'device-layout'
    const loading = ref(true)
    const hasCachedDevices = ref(false)
    const hasLoadedDevices = ref(false)
    const skeletonGroups = ref([4])

    const loadSkeletonGroups = () => {
        try {
            const cookie = document.cookie.split('; ').find(item => item.startsWith(`${layoutCookieKey}=`))
            if (!cookie) return
            const groups = JSON.parse(decodeURIComponent(cookie.slice(layoutCookieKey.length + 1)))
            if (!Array.isArray(groups) || groups.length > 1000 ||
                !groups.every(count => Number.isSafeInteger(count) && count > 0 && count <= 10000) ||
                groups.reduce((total, count) => total + count, 0) > 10000) {
                throw new Error('Invalid device layout')
            }
            skeletonGroups.value = groups
        } catch (err) {
            console.warn('Failed to load device layout:', err)
        }
    }

    const loadCachedDevices = () => {
        try {
            const cachedDevices = sessionStorage.getItem(deviceStorageKey)
            if (cachedDevices === null) return

            const parsedDevices = JSON.parse(cachedDevices)
            if (!Array.isArray(parsedDevices)) {
                console.warn('Cached devices data format is invalid')
                return
            }
            devices.value = parsedDevices
            hasCachedDevices.value = true
        } catch (err) {
            console.error('Failed to load cached devices:', err)
        }
    }

    const storeDevices = (deviceList) => {
        try {
            sessionStorage.setItem(deviceStorageKey, JSON.stringify(deviceList))
        } catch (err) {
            console.error('Failed to store devices:', err)
        }
    }

    onMounted(async () => {
        loadSkeletonGroups()
        loadCachedDevices()
        try {
            console.log('Loading devices from backend...')
            const data = await OS2IoTService.getDevices()
            // Verify data format
            if (!Array.isArray(data.devices)) {
                throw new Error('Invalid devices data format')
            }
            console.log('Devices loaded:', data.devices)
            hasLoadedDevices.value = true
            devices.value = data.devices
            storeDevices(data.devices)
        } catch (err) {
            console.error('Failed to load devices:', err)
        } finally {
            loading.value = false
        }
    })


    /* Device grouping and sorting */

    const devicesByType = computed(() => {
        const groups = {}
        const list = Array.isArray(devices.value) ? devices.value : []
        list.forEach(device => {
            const type = device?.deviceModel?.body?.name ?? 'Ukendt'
            if (!groups[type]) groups[type] = []
            groups[type].push(device)
        })
        return sortGroups(groups)
    })

    const devicesByLocation = computed(() => {
        const groups = {}
        const list = Array.isArray(devices.value) ? devices.value : []
        list.forEach(device => {
            const location = toStringOrNull(device?.commentOnLocation) ?? 'Ukendt'
            if (!groups[location]) groups[location] = []
            groups[location].push(device)
        })
        return sortGroups(groups)
    })

    watch(devicesByLocation, groups => {
        if (!hasLoadedDevices.value) return
        const counts = Object.values(groups).map(group => group.length)
        const value = encodeURIComponent(JSON.stringify(counts))
        try {
            document.cookie = `${layoutCookieKey}=${value}; Max-Age=31536000; Path=/; SameSite=Lax${location.protocol === 'https:' ? '; Secure' : ''}`
            if (!document.cookie.split('; ').includes(`${layoutCookieKey}=${value}`)) {
                console.warn('Failed to store device layout cookie')
            }
        } catch (err) {
            console.error('Failed to store device layout:', err)
        }
    })

    const deviceList = computed(() => {
        return currentView.value === 'model' ? devicesByType.value : devicesByLocation.value
    })


    /* Toggle device details */

    const showDeviceDetails = (device) => {
        if (deviceDetails.value) {
            selectedDevice.value = device
            deviceDetails.value.showSidebar()
        }
    }


    /* Device search and filtering */ 

    const searchQuery = ref('')

    const filteredDevices = computed(() => {
        const q = searchQuery.value.trim().toLowerCase()
        if (!q) return deviceList.value
        let filteredList = {}
        for (const [group, devs] of Object.entries(deviceList.value)) {
            const matchedDevices = devs.filter(device => {
                const name = (device.name || '').toLowerCase()
                const location = (device.commentOnLocation || '').toLowerCase()
                const model = (device.deviceModel?.body?.name || '').toLowerCase()
                const eui = (device.deviceEUI || '').toLowerCase()
                return name.includes(q) || location.includes(q) || model.includes(q) || eui.includes(q)
            })
            if (matchedDevices.length > 0) {
                filteredList[group] = matchedDevices
            }
        }
        console.log('Filtered devices:', filteredList)
        return filteredList
    })

    const onSearchChanged = (val) => {
        searchQuery.value = val
    }

    const onViewChanged = (val) => {
        // console.log('View changed to:', val)
        currentView.value = val
    }


    /* Patch device details */

    const onDevicePatch = async ({ key, value }) => {
        if (!selectedDevice.value || !selectedDevice.value.id) return
        const deviceId = selectedDevice.value.id
        try {
            const response = await OS2IoTService.patchDevice(deviceId, { [key]: value })
            // Update local state after successful update
            selectedDevice.value[key] = value
            // Also update the main devices list to reflect changes in the UI
            const deviceIndex = devices.value.findIndex(d => d.id === deviceId)
            if (deviceIndex !== -1) {
                if (key === 'deviceModelId') {
                    // If device model was changed, we need to update the whole device model object in the devices list
                    const newModel = response.deviceModel
                    if (newModel)
                        devices.value[deviceIndex]['deviceModel'] = newModel
                    else 
                        devices.value[deviceIndex]['deviceModel'] = null
                } else
                    devices.value[deviceIndex][key] = value
            }
            deviceDetails.value.onKeyEdited(key, true)
        } catch (err) {
            console.error('Failed to update device:', err)
            deviceDetails.value.onKeyEdited(key, false, 'Der opstod en fejl under opdatering af enheden.')
        }
    }

    const onAddDevice = async (device) => {
        try {
            const response = await OS2IoTService.addDevice(device)
            if (response.error) {
                throw new Error(response.error)
            }
            console.log('Device added successfully:', response)
            deviceToolbar.value.onDeviceAdded({ ...device, ...response })
            devices.value.push(response) // Assuming the response contains the newly created device object
            showDeviceDetails(devices.value[devices.value.length - 1]) // Show details of the newly added device
        } catch (err) {
            console.error('Failed to add device:', err)
            deviceToolbar.value.onDeviceAdded({ ...device, 'error': err.message })
        }
    }

</script>

<template>
    <DeviceToolbar ref="deviceToolbar" @search-changed="onSearchChanged" @view-changed="onViewChanged" @add-device="onAddDevice" />
    <DeviceDetails ref="deviceDetails" @close="selectedDevice = {}" :device="selectedDevice" @patch="onDevicePatch" />

    <div class="content-margin">

        <div v-if="loading && !hasCachedDevices" role="status" aria-label="Indlæser enheder">
            <div v-for="(count, index) in skeletonGroups" :key="index" class="device-group" aria-hidden="true">
                <div class="device-group-name"><div class="skeleton skeleton-heading"></div></div>
                <div class="device-list">
                    <div v-for="device in count" :key="device" class="device-item skeleton-card">
                        <div class="skeleton skeleton-name"></div>
                        <div class="device-info">
                            <div class="skeleton skeleton-line"></div>
                            <div class="skeleton skeleton-line"></div>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <div v-else v-for="(group, groupName) in filteredDevices" :key="groupName" class="device-group">
            <div class="device-group-name">{{ groupName }}</div>

            <div class="device-list">
                <div
                    v-for="device in group"
                    :key="device.id"
                    :class="['device-item', { 'offline': device.latestReceivedMessage?.sentTime == undefined || timeAgoHours(device.latestReceivedMessage?.sentTime) > state.values.thresholds.lastSeen.offline, 'warning': device.latestReceivedMessage?.sentTime !== undefined && timeAgoHours(device.latestReceivedMessage?.sentTime) > state.values.thresholds.lastSeen.warning, 'selected': selectedDevice && selectedDevice.id === device.id }]"
                    @click="showDeviceDetails(device)"
                    >
                    <div class="device-name">
                        <div class="status">
                            <div v-if="device.latestReceivedMessage?.rssi !== undefined" :class="{ 'warning': device.latestReceivedMessage?.rssi !== undefined && device.latestReceivedMessage?.rssi <= state.values.thresholds.rssi.warning, 'error': device.latestReceivedMessage?.rssi !== undefined && device.latestReceivedMessage?.rssi <= state.values.thresholds.rssi.error }">
                                {{ device.latestReceivedMessage?.rssi }}&nbsp;<i class="fa-solid fa-wifi"></i>
                            </div>
                            <div v-if="device.lorawanSettings?.deviceStatusBattery !== undefined && device.lorawanSettings?.deviceStatusBattery !== -1" :class="{ 'warning': device.lorawanSettings?.deviceStatusBattery !== undefined && device.lorawanSettings?.deviceStatusBattery <= state.values.thresholds.battery.warning }">
                                {{ parseInt(device.lorawanSettings?.deviceStatusBattery ?? 0) }}%&nbsp;<i class="fa-solid fa-battery-three-quarters"></i>
                            </div>
                        </div>
                        {{ device.name }}
                        <!-- <span :class="['device-health', device.status.toLowerCase()]">●</span> -->
                    </div>
                    <div class="device-info">
                        <div class="last-seen"><i class="fa-solid fa-clock"></i>
                            <template v-if="device.latestReceivedMessage?.sentTime">{{ formatTimeAgo(device.latestReceivedMessage?.sentTime) }} siden</template>
                            <template v-else>Ukendt</template>
                        </div>
                        <!-- <div :class="['synced-ento', device.isSyncedWithEnto ? 'synced' : 'not-synced']"><i :class="['fa-solid', 'fa-chart-line', ]"></i> {{ device.isSyncedWithEnto ? 'Seneste data findes i Ento' : 'Data mangler i Ento' }}</div> -->
                        <div class="device-model" v-if="currentView !== 'model'"><i class="fa-solid fa-microchip"></i> {{ device.deviceModel?.body?.name }}</div>
                        <div class="location" v-if="currentView !== 'lokation'"><i class="fa-solid fa-house-chimney"></i> {{ device.commentOnLocation ?? 'Ukendt' }}</div>
                        
                    </div>

                    <!-- Error banner -->
                    <!-- <div v-if="device.error || device.status == 'Offline'" :class="['device-message', device.error ? 'error' : 'offline']"  aria-live="polite">
                        <div :class="{ 'scroll-content': device.error?.length > 34 }">
                            <span v-if="device.error" class="text">{{ device.error }}</span>
                            <span v-else class="text">Enheden er offline</span>
                        </div>
                    </div> -->

                </div><!-- /device-item -->
            </div><!-- /device-list -->
        </div>

    </div>
    <div class="device-details">
        <!-- Placeholder for device details view -->
    </div>
</template>

<style scoped>
    .content-margin {
        margin-top: calc(1.8rem + 3.5rem); /* Add 3.5rem for device toolbar */
        margin-bottom: 2rem;
        padding-right: 35rem; /* Add space for device device details */
    }
    .device-group {
        margin-top: 2rem;
    }
        .device-group-name {
            font-size: 1.4rem;
            font-weight: 600;
            margin-bottom: 1rem;
        }

    .device-list {
        display: flex;
        flex-wrap: wrap;
        gap: 1rem;
    }
    .device-item {
        position: relative;
        padding: 0.7rem 1rem;
        width: 15.5rem;
        height: 12.5rem;
        background-color: var(--color-device-card-default);
        border-radius: 0.5rem;
        overflow: hidden;
        user-select: none;
        cursor: pointer;
        transition: outline 0.15s;
        outline: 0.1rem solid transparent;
        display: flex;
        flex-direction: column;
    }
    .device-item:hover {
        outline: 0.1rem solid var(--color-device-card-outline-hover);
    }
    .device-item.selected {
        outline: 0.1rem solid var(--color-device-card-outline-selected);
    }
    .device-item.error {
        background-color: var(--color-device-card-error);
    }
    .device-item.warning {
        background-color: var(--color-device-card-warning);
    }
    .device-item.offline {
        background-color: var(--color-device-card-offline);
    }
    .skeleton-card {
        background-color: var(--color-surface-panel);
        cursor: default;
    }
    .skeleton-card:hover {
        outline-color: transparent;
    }
    .skeleton {
        background-color: var(--color-text-muted);
        border-radius: 0.25rem;
        opacity: 0.2;
        animation: skeleton-pulse 1.5s ease-in-out infinite;
    }
    .skeleton-heading {
        width: 10rem;
        height: 1lh;
    }
    .skeleton-name {
        width: 65%;
        height: 1.1rem;
    }
    .skeleton-line {
        width: 55%;
        height: 0.9rem;
    }
    @keyframes skeleton-pulse {
        50% { opacity: 0.4; }
    }
    @media (prefers-reduced-motion: reduce) {
        .skeleton { animation: none; }
    }
        .device-name {
            font-size: 1.1rem;
            font-weight: 500;
        }
        .status {
            display: flex;
            flex-direction: column;
            align-items: flex-end;
            gap: 0.6rem;
            float: right;
            font-size: 0.7rem;
            padding-top: 0.4rem;
        }
        .status > div {
            display: flex;
            align-items: center;
            gap: 0.2rem;
            color: var(--color-text-subtle);
        }
            .status .warning {
                color: var(--color-status-warning) !important;
            }
            .status .error {
                color: var(--color-status-error) !important;
            }

    .device-info {
        margin-top: auto;
        margin-bottom: 0.5rem;
        font-size: 0.9rem;
        color: var(--color-text-primary);
        display: flex;
        flex-direction: column;
        gap: 0.3rem;
    }
        .device-info > div {
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }
        .device-info i {
            font-size: 0.7rem;
            transform: translateY(15%);
        }
        .device-info .device-model {
            color: var(--color-device-model);
        }
        .device-info .location {
            color: var(--color-device-location);
        }

    .device-message {
        position: absolute;
        bottom: 0;
        left: 0;
        right: 0;
        padding: 0.4rem 1rem;
        overflow: hidden;
        white-space: nowrap;
    }
    .device-message.error {
        background-color: var(--color-banner-error);
    }
    .device-message.warning {
        background-color: var(--color-banner-warning);
    }
    .device-message.offline {
        background-color: var(--color-banner-offline);
    }
        .device-message .scroll-wrap {
            width: 100%;
            overflow: hidden;
        }
        .device-message .scroll-content {
            display: inline-block;
            white-space: nowrap;
            transform: translateX(100%);
            animation: marquee 12s linear infinite;
            color: var(--color-text-strong);
        }
        .device-message .text {
            margin-right: 1rem;
            color: var(--color-text-strong);
            font-size: 0.9rem;
        }
        @keyframes marquee {
            0% { transform: translateX(100%); }
            100% { transform: translateX(-100%); }
        }
</style>