import { get, set } from '../core'
export const openExport = () => get().project && set({ modal: { type: 'export', seqs: [get().project.active] } })
