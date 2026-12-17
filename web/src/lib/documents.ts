export const extensions = ['.txt', '.md', '.pdf', '.docx', '.csv', '.xlsx']

export function documentError(files: File[]): string | null {
  if (files.length > 3) return 'Attach up to three files.'
  for (const file of files) {
    if (!extensions.some(ext => file.name.toLowerCase().endsWith(ext))) return `Unsupported file: ${file.name}`
    if (!file.size || file.size > 1024 * 1024) return `${file.name} must be nonempty and at most 1 MB.`
  }
  return null
}

export function encodeDocument(file: File): Promise<{ name: string; data: string }> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error(`Could not read ${file.name}`))
    reader.onload = () => resolve({ name: file.name, data: String(reader.result).split(',')[1] })
    reader.readAsDataURL(file)
  })
}
