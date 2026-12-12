/**
 * Reduce una foto antes de subirla: lado mayor máx. 1600 px y JPEG al 75 %.
 * Una foto de celular de 4-8 MB queda en unos 200-400 KB. El servidor la vuelve a
 * comprimir (WEBP) y valida; esto solo ahorra datos móviles y tiempo de subida.
 */
const MAX_SIDE = 1600;
const QUALITY = 0.75;

export async function compressImage(file: File): Promise<File> {
  if (!file.type.startsWith("image/")) throw new Error("El archivo tiene que ser una imagen.");

  let bitmap: ImageBitmap;
  try {
    // `imageOrientation` respeta la rotación EXIF de las fotos de celular.
    bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    // Formato que el navegador no decodifica (ej. HEIC): se manda tal cual y el servidor decide.
    return file;
  }

  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  const width = Math.max(1, Math.round(bitmap.width * scale));
  const height = Math.max(1, Math.round(bitmap.height * scale));

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    bitmap.close();
    return file;
  }
  // Fondo blanco: los PNG con transparencia no deben quedar negros en JPEG.
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);
  ctx.drawImage(bitmap, 0, 0, width, height);
  bitmap.close();

  const blob: Blob | null = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", QUALITY));
  if (!blob || blob.size >= file.size) return file;

  const name = file.name.replace(/\.[^.]+$/, "") || "comprobante";
  return new File([blob], `${name}.jpg`, { type: "image/jpeg" });
}
