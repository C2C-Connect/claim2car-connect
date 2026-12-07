export type VinFailure = 'INVALID_INPUT' | 'INPUT_TOO_LONG' | 'INVALID_LENGTH' | 'ILLEGAL_CHARACTERS' | 'CHECKSUM_MISMATCH' | 'INVALID_CHECKSUM_APPLICABILITY' | 'INVALID_WMI_REGION';
export type ChecksumApplicability = 'AUTO' | 'PRE_1981';
export type VinScope = 'format-and-check-digit-only' | 'format-only-checksum-not-applicable';
export type VinValidationStatus = 'ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED' | 'FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE';
export type VinChecksumStatus = 'PASS' | 'NOT_APPLICABLE';
export type VinApplicabilitySource = 'AUTO_NA_WMI' | 'AUTO_NON_NA_WMI' | 'OPERATOR_PRE_1981';
interface VinBase {
  readonly scope: VinScope;
  readonly rawVin: string | null;
  readonly vin: string | null;
  readonly normalizationChanged: boolean;
  readonly expectedCheckDigit: string | null;
  readonly receivedCheckDigit: string | null;
  readonly uncertaintyCode: string | null;
  readonly recaptureRequired: boolean;
  readonly validationStatus: VinValidationStatus | null;
  readonly checksumStatus: VinChecksumStatus | null;
  readonly applicabilitySource: VinApplicabilitySource | null;
}
export interface VinValid extends VinBase {
  readonly ok: true;
  readonly reason: null | 'CHECKSUM_NOT_APPLICABLE';
  readonly message: null;
  readonly rawVin: string;
  readonly vin: string;
}
export interface VinInvalid extends VinBase {
  readonly ok: false;
  readonly reason: VinFailure;
  readonly message: 'VIN VALIDATION FAILED: Recapture VIN Plate';
}
export type VinValidation = VinValid | VinInvalid;
export const VIN_WEIGHTS: readonly number[];
export function validateVin(input: unknown, checksumApplicability?: ChecksumApplicability): VinValidation;
