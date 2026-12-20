import type { AiModelOption } from '../../api/types'

const ONLY_MODEL: AiModelOption[] = [{ id: 'deepseek-flash', label: 'DeepSeek V4.1 Flash' }]

/** 供页面内展示/确认当前唯一可用模型（仅限 DeepSeek V4.1 Flash） */
export function AiModelSelect({
  value,
  options,
  disabled,
  onChange,
}: {
  value: string
  options?: AiModelOption[]
  disabled?: boolean
  onChange: (modelId: string) => void
}) {
  const list = options && options.length > 0 ? options : ONLY_MODEL
  const current = list.some((m) => m.id === value) ? value : list[0].id
  return (
    <select
      aria-label="选择 DeepSeek 模型"
      value={current}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
      className="h-6 rounded border border-line bg-white px-1.5 text-[11px] text-ink-2 focus:border-accent/60 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
    >
      {list.map((m) => (
        <option key={m.id} value={m.id}>
          {m.label}
        </option>
      ))}
    </select>
  )
}

/** 后端尚未填入内置密钥时的只读提示（前端不向访客开放 Key 输入） */
export function AiDisabledNotice() {
  return (
    <div className="rounded-md border border-line-soft bg-canvas px-3 py-2.5 text-[11px] leading-relaxed text-ink-3">
      后端暂未启用内置 DeepSeek 服务：请在后端目录放入{' '}
      <code className="rounded bg-white px-1 py-0.5 text-ink-2">data/deepseek_key.txt</code> 或设置环境变量{' '}
      <code className="rounded bg-white px-1 py-0.5 text-ink-2">DEEPSEEK_API_KEY</code> 后重启后端即可直接使用，无需访客输入密钥。
    </div>
  )
}
