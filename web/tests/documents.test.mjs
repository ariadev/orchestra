import assert from 'node:assert/strict'
import test from 'node:test'
import { documentError } from '../src/lib/documents.ts'

test('document selection enforces size, count and file types', () => {
  const file = { name: 'data.CSV', size: 1024 * 1024 }
  assert.equal(documentError([]), null)
  assert.equal(documentError([file, file, file]), null)
  assert.ok(documentError([file, file, file, file]))
  assert.ok(documentError([{ ...file, size: 0 }]))
  assert.ok(documentError([{ ...file, size: file.size + 1 }]))
  assert.ok(documentError([{ ...file, name: 'data.csv.js' }]))
  for (const ext of ['txt', 'md', 'pdf', 'docx', 'xlsx']) {
    assert.equal(documentError([{ ...file, name: `ref.${ext}` }]), null)
  }
})
