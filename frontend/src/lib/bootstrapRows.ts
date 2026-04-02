import type { ConversionPayload, HierarchyNode } from '@/types/conversion'
import type { EbomGridRow } from '@/types/ebomGrid'

function walkHierarchy(node: HierarchyNode, out: EbomGridRow[]) {
  out.push({
    rowId: crypto.randomUUID(),
    item_code: node.item_code,
    description: node.description,
    qty: typeof node.qty === 'number' ? node.qty : Number(node.qty) || 0,
    unit: node.unit || 'pcs',
    category: node.category || '',
    parent: node.parent != null && node.parent !== '' ? String(node.parent) : '',
  })
  for (const ch of node.children ?? []) walkHierarchy(ch, out)
}

/** Reconstruct editable rows when source_items missing (older sessions). */
export function bootstrapRowsFromConversion(c: ConversionPayload): EbomGridRow[] {
  const out: EbomGridRow[] = []
  if (c.mbom.hierarchy?.length) {
    for (const root of c.mbom.hierarchy) walkHierarchy(root, out)
  } else {
    for (const a of c.mbom.assemblies) {
      for (const comp of a.components) {
        out.push({
          rowId: crypto.randomUUID(),
          item_code: comp.item_code,
          description: comp.description,
          qty: comp.qty,
          unit: comp.unit || 'pcs',
          category: comp.category || '',
          parent: comp.parent != null && comp.parent !== '' ? String(comp.parent) : '',
        })
      }
    }
  }
  for (const u of c.mbom.unclassified) {
    out.push({
      rowId: crypto.randomUUID(),
      item_code: u.item_code,
      description: u.description,
      qty: u.qty,
      unit: u.unit || 'pcs',
      category: u.category || '',
      parent: u.parent != null && u.parent !== '' ? String(u.parent) : '',
    })
  }
  return out
}
