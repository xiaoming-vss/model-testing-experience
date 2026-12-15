import '@/app/styles/buttons.css'
import { StyleProvider } from '@ant-design/cssinjs'
import { App as AntdApp, ConfigProvider, theme as antdTheme, type ThemeConfig } from 'antd'
import { useEffect, useLayoutEffect, type ReactNode } from 'react'
import { bindFeedbackMessage } from '@/shared/utils/feedback'
import { startThemeSync, useThemeStore } from '@/shared/theme/theme.store'

const themeConfig = {
  token: {
    fontFamily: 'var(--app-font-sans)',
    fontSize: 13,
    colorPrimary: '#2563c9',
    colorInfo: '#2563c9',
    colorLink: '#2563c9',
    colorLinkHover: '#1d4fa5',
    colorLinkActive: '#193f83',
    colorBgBase: '#f5f8fc',
    colorBgContainer: '#ffffff',
    colorBgElevated: '#ffffff',
    colorBgLayout: '#f8fafd',
    colorBorder: '#c7d0e3',
    colorBorderSecondary: '#d3ddeb',
    colorText: '#35455d',
    colorTextSecondary: '#5d6e87',
    colorTextTertiary: '#65758d',
    colorTextQuaternary: '#98a2bd',
    borderRadius: 10,
  },
  components: {
    Input: { colorBgContainer: '#f5f8fc', colorBorder: '#d3e0f0' },
    Select: { colorBgContainer: '#f5f8fc', colorBorder: '#d3e0f0' },
    Button: {
      borderRadius: 8,
      defaultShadow: 'none',
      primaryShadow: 'none',
      dangerShadow: 'none',
      fontWeight: 500,
    },
    Layout: {
      headerBg: '#f5f8fc',
      siderBg: '#f5f8fc',
      bodyBg: '#f8fafd',
      triggerBg: '#f5f8fc',
    },
    Menu: {
      itemBg: 'transparent',
      itemColor: '#5d6e87',
      itemSelectedColor: '#2563c9',
      itemHoverColor: '#1d4fa5',
      itemSelectedBg: '#e8f1ff',
      itemHoverBg: '#eaf1fb',
    },
  },
}

// Ant Design needs concrete values for its palette algorithms. Keep these aligned
// with the Primer-inspired primitives in github-dark-tokens.css.
const darkThemeConfig: ThemeConfig = {
  algorithm: antdTheme.darkAlgorithm,
  token: {
    ...themeConfig.token,
    colorPrimary: '#58a6ff',
    colorInfo: '#58a6ff',
    colorSuccess: '#3fb950',
    colorWarning: '#d29922',
    colorError: '#f85149',
    colorBgBase: '#0b0f14',
    colorBgContainer: '#11161d',
    colorBgElevated: '#171d26',
    colorBgLayout: '#0b0f14',
    colorBorder: '#262e39',
    colorBorderSecondary: '#262e39',
    colorText: '#e6edf3',
    colorTextSecondary: '#7d8590',
    colorTextTertiary: '#7d8590',
    colorTextQuaternary: '#58606b',
    colorLink: '#58a6ff',
    colorLinkHover: '#79c0ff',
    colorLinkActive: '#58a6ff',
  },
  components: {
    Button: themeConfig.components.Button,
    Layout: { headerBg: '#11161d', siderBg: '#11161d', bodyBg: '#0b0f14', triggerBg: '#11161d' },
    Menu: {
      itemBg: 'transparent', itemColor: '#7d8590', itemSelectedColor: '#58a6ff',
      itemHoverColor: '#e6edf3', itemSelectedBg: '#1d242f', itemHoverBg: '#1d242f',
    },
  },
}

function FeedbackProvider({ children }: { children: ReactNode }) {
  const { message } = AntdApp.useApp()

  useEffect(() => {
    bindFeedbackMessage(message)
  }, [message])

  return children
}

export function ThemeProvider({ children, layer = false }: { children: ReactNode; layer?: boolean }) {
  const resolvedTheme = useThemeStore((state) => state.resolvedTheme)
  useLayoutEffect(startThemeSync, [])
  const content = (
    <ConfigProvider theme={resolvedTheme === 'dark' ? darkThemeConfig : themeConfig}>
      <AntdApp component="div" message={{ top: 64, maxCount: 3, pauseOnHover: true }}>
        <FeedbackProvider>{children}</FeedbackProvider>
      </AntdApp>
    </ConfigProvider>
  )
  // jsdom 无法完整解析 @layer，关闭动画的测试会在关闭态卡住；仅生产入口开启 layer。
  return layer ? <StyleProvider layer>{content}</StyleProvider> : content
}
