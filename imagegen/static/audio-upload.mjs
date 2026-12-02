const MAX_AUDIO_UPLOAD_BYTES = 1_000_000_000;

export function audioUploadError(file){
  if(file.size===0)return 'Аудиофайл пуст.';
  if(file.size>MAX_AUDIO_UPLOAD_BYTES)return 'Аудиофайл должен быть не больше 1 ГБ.';
  return null;
}

export async function uploadAudio(api,projectId,file){
  const error=audioUploadError(file);
  if(error)throw new Error(error);
  return api(`/projects/${projectId}/edit/audio`,file);
}
