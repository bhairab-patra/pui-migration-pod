import { Picture } from '../../core/models';

const MOST = 4;
const LARGEST = 4_000_000;

/** Adds the chosen files to the pictures already there. `problem` says why a file was not taken. */
export async function addPictures(files: FileList | null, already: () => Picture[], problem: (text: string) => void): Promise<Picture[]> {
  const added: Picture[] = [];
  for (const file of Array.from(files ?? [])) {
    if (!/^image\/(png|jpeg|webp|gif)$/.test(file.type)) { problem(`${file.name}: attach a PNG, JPG, WebP or GIF picture.`); continue; }
    if (file.size > LARGEST) { problem(`${file.name} is larger than 4 MB. Use a smaller screenshot.`); continue; }
    const data = await new Promise<string>((done) => { const reader = new FileReader(); reader.onload = () => done(String(reader.result)); reader.readAsDataURL(file); });
    added.push({ name: file.name, data });
  }
  const all = [...already(), ...added];
  if (all.length > MOST) problem('At most 4 pictures can be attached to one request.');
  return all.slice(0, MOST);
}
