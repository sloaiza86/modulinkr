import { readFile } from 'node:fs/promises'
import { join } from 'node:path'

// Se incluye todo el rectángulo de la navegación, también las esquinas y los contadores.
export async function changedNavigationPixels(page, output, key) {
  const shots = await Promise.all(['v52','main'].map(async name =>
    (await readFile(join(output,key+'-'+name+'.png'))).toString('base64')))
  return page.evaluate(async data => {
    const [a,b] = await Promise.all(data.map(async png=>{
      const img = new Image()
      img.src = 'data:image/png;base64,'+png
      await img.decode()
      const canvas=document.createElement('canvas')
      canvas.width=img.width
      canvas.height=img.height
      const ctx=canvas.getContext('2d')
      ctx.drawImage(img,0,0)
      return ctx.getImageData(0,0,img.width,img.height)
    }))
    if (a.width!==b.width || a.height!==b.height) throw Error('Menu dimensions differ')
    let changed=0
    for (let y=0;y<a.height;y++) for (let x=0;x<a.width;x++) {
      const i=(y*a.width+x)*4
      if ([0,1,2,3].some(c=>a.data[i+c]!==b.data[i+c])) changed++
    }
    return changed
  },shots)
}
