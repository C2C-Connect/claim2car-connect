/** Browser/Node VIN validation; parity with app/vin_guard.py. */
export const VIN_WEIGHTS = Object.freeze([8,7,6,5,4,3,2,10,0,9,8,7,6,5,4,3,2]);
const VALUES = Object.freeze({A:1,B:2,C:3,D:4,E:5,F:6,G:7,H:8,J:1,K:2,L:3,M:4,N:5,P:7,R:9,S:2,T:3,U:4,V:5,W:6,X:7,Y:8,Z:9});
const MESSAGE = 'VIN VALIDATION FAILED: Recapture VIN Plate';
const SCOPE = 'format-and-check-digit-only';
const NA_WMI_PREFIXES = new Set(['1','2','3','4','5']);

export function validateVin(input, checksumApplicability='AUTO') {
  const rawVin = typeof input === 'string' && input.length <= 256 ? input : null;
  let vin = null;
  const fail = (reason, expectedCheckDigit=null) => Object.freeze({
    ok:false,reason,message:MESSAGE,scope:SCOPE,rawVin,vin,
    normalizationChanged:rawVin !== null && vin !== null && rawVin !== vin,
    expectedCheckDigit,receivedCheckDigit:vin?.length===17 ? vin[8] : null,
    uncertaintyCode:reason,recaptureRequired:true,
    validationStatus:null,checksumStatus:null,applicabilitySource:null
  });
  const notApplicable = (source) => Object.freeze({
    ok:true,reason:'CHECKSUM_NOT_APPLICABLE',message:null,
    scope:'format-only-checksum-not-applicable',rawVin,vin,
    normalizationChanged:rawVin !== vin,expectedCheckDigit:null,
    receivedCheckDigit:vin.length===17 ? vin[8] : null,
    uncertaintyCode:'CHECKSUM_NOT_APPLICABLE',recaptureRequired:false,
    validationStatus:'FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE',
    checksumStatus:'NOT_APPLICABLE',applicabilitySource:source
  });
  if (!['AUTO','PRE_1981'].includes(checksumApplicability)) return fail('INVALID_CHECKSUM_APPLICABILITY');
  if (typeof input !== 'string') return fail('INVALID_INPUT');
  if (input.length > 256) return fail('INPUT_TOO_LONG');
  if (/[^\x00-\x7F]/.test(input)) return fail('ILLEGAL_CHARACTERS');
  vin = input.replace(/[^A-Za-z0-9]/g,'').toUpperCase();
  if (vin && !/^[A-HJ-NPR-Z0-9]+$/.test(vin)) return fail('ILLEGAL_CHARACTERS');
  if (checksumApplicability === 'PRE_1981') {
    if (vin.length < 5 || vin.length > 17) return fail('INVALID_LENGTH');
    return notApplicable('OPERATOR_PRE_1981');
  }
  if (vin.length !== 17) return fail('INVALID_LENGTH');
  if (vin[0] === '0') return fail('INVALID_WMI_REGION');
  if (!NA_WMI_PREFIXES.has(vin[0])) return notApplicable('AUTO_NON_NA_WMI');
  const sum = [...vin].reduce((total,char,index) => total +
    (char >= '0' && char <= '9' ? Number(char) : VALUES[char]) * VIN_WEIGHTS[index],0);
  const remainder = sum % 11;
  const expectedCheckDigit = remainder === 10 ? 'X' : String(remainder);
  const ok = vin[8] === expectedCheckDigit;
  return Object.freeze({
    ok,reason:ok ? null : 'CHECKSUM_MISMATCH',message:ok ? null : MESSAGE,
    scope:SCOPE,rawVin,vin,normalizationChanged:rawVin !== vin,
    expectedCheckDigit,receivedCheckDigit:vin[8],
    uncertaintyCode:ok ? null : 'CHECKSUM_MISMATCH',recaptureRequired:!ok,
    validationStatus:ok ? 'ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED' : null,
    checksumStatus:ok ? 'PASS' : null,
    applicabilitySource:ok ? 'AUTO_NA_WMI' : null
  });
}
