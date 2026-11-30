import { describe, expect, it } from 'vitest';
import '@/i18n';
import { onnxRefusal } from './useOnnxSupport';

describe('ONNX for photo classifiers', () => {
  it('explains the refusal in plain words', () => {
    const text = onnxRefusal({ supported: false, code: 'onnx_images_not_supported', params: {} });
    expect(text).toMatch(/not available for image classifiers/);
    expect(text).toMatch(/prediction endpoint/);
  });
});
