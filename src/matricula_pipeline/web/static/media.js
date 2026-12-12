async function showUploadedMedia(form, detail, mediaId) {
  const gallery=form.closest('[data-media-gallery],.source-media') || form.closest('.media-detail-layout')?.querySelector('section.panel');
  if(gallery){
    const response=await fetch(detail+'/preview');
    if(!response.ok)throw new Error('Predogleda ni mogoče osvežiti.');
    const template=document.createElement('template');template.innerHTML=await response.text();
    const preview=template.content.firstElementChild;
    const existing=[...gallery.querySelectorAll('[data-media-id]')].find(item=>item.dataset.mediaId===mediaId);
    if(existing)existing.replaceWith(preview);else gallery.append(preview);
  } else {
    const grid=document.querySelector('.media-grid');
    if(grid){
      const response=await fetch(location.href);
      if(!response.ok)throw new Error('Zbirke ni mogoče osvežiti.');
      const documentCopy=new DOMParser().parseFromString(await response.text(),'text/html');
      grid.replaceChildren(...documentCopy.querySelector('.media-grid').childNodes);
    }
  }
}

// Upload state follows the durable local job, including an explicit cancellation path.
document.querySelectorAll('[data-media-upload]').forEach((form) => {
  const status=form.querySelector('[data-upload-status]');
  const cancel=form.querySelector('[data-cancel-upload]');
  const submit=form.querySelector('[type=submit],button:not([type])');
  let jobUrl=null, busy=false, cancelRequested=false;
  cancel.addEventListener('click',async()=>{
    cancelRequested=true;
    if(jobUrl){
      try{const response=await fetch(jobUrl+'/cancel',{method:'POST'});const result=await response.json();status.textContent=response.ok?'Preklicano. Začasne datoteke se čistijo.':result.error;}catch{status.textContent='Preklica ni bilo mogoče potrditi. Preveri stanje obdelave.';}
    } else status.textContent='Preklic bo potrjen po končanem prenosu.';
  });
  form.addEventListener('submit',async(event)=>{
    event.preventDefault();if(busy)return;busy=true;cancelRequested=false;submit.disabled=true;cancel.hidden=false;
    try{
      const profilePerson=form.querySelector('[name=use_as_profile]:checked')?.value;
      const base=window.RodWorkspace ? await (await fetch(form.action.replace('/media/uploads','/change-base')+'?replace='+encodeURIComponent(form.elements.replace_id?.value||''))).json() : null;
      status.textContent='Nalaganje …';
      const response=await fetch(form.action,{method:'POST',body:new FormData(form)});
      if(!response.ok){const text=await response.text();let error;try{error=JSON.parse(text).error;}catch{error='Nalaganje ni uspelo. Preveri velikost datoteke in povezavo.';}throw new Error(error);}
      jobUrl=(await response.json()).job_url;
      if(cancelRequested)await fetch(jobUrl+'/cancel',{method:'POST'});
      while(true){
        const result=await fetch(jobUrl);if(!result.ok)throw new Error('Stanja obdelave ni mogoče pridobiti.');
        const job=await result.json();
        if(job.status==='ready'){
          status.textContent='Pripravljeno';
          const detail=form.action.replace('/uploads','/'+job.media_id);
          const link=document.createElement('a');link.href=detail;link.textContent='Odpri shranjeno gradivo';link.className='text-link';status.append(' · ',link);
          try{await showUploadedMedia(form,detail,job.media_id);}catch{status.append(' · Gradivo je shranjeno; za predogled odpri povezavo ali osveži prikaz.');}
          if(base){await fetch(form.action.replace('/media/uploads','/upload-change'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...base,media_id:job.media_id})});}
          if(profilePerson){
            try{
              const response=await fetch(detail);
              if(!response.ok)throw new Error('Podatkov slike ni mogoče pridobiti.');
              const documentCopy=new DOMParser().parseFromString(await response.text(),'text/html');
              const editor=documentCopy.querySelector('[data-profile-editor]');
              if(!editor)throw new Error('Za profilno fotografijo izberi slikovno datoteko.');
              const width=Number(editor.dataset.width),height=Number(editor.dataset.height),size=Math.min(width,height);
              const x1=Math.floor((width-size)/2),y1=Math.floor((height-size)/2);
              const profiles=JSON.parse(editor.querySelector('[data-profiles]').textContent),current=profiles[profilePerson];
              const expected=current?Object.fromEntries(['media_id','x1','x2','y1','y2'].map(key=>[key,current[key]])):null;
              const endpoint=editor.dataset.endpoint.replace('/people/1/profile','/people/'+profilePerson+'/profile');
              const saved=await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({media_id:job.media_id,x1,x2:x1+size,y1,y2:y1+size,expected})});
              const result=await saved.json();if(!saved.ok)throw new Error(result.error);
              window.RodWorkspace ? await window.RodWorkspace.refresh() : location.reload();
            }catch(error){status.append(' · Gradivo je shranjeno, profilna fotografija pa ni nastavljena: '+error.message);}
          }
          form.querySelector('[name=file]').value='';
          if(form.dataset.manualSave==='true')window.RodWorkspace?.flashSaved(form);
          form.dispatchEvent(new CustomEvent('media-ready',{detail:job}));break;
        }
        if(job.status==='error')throw new Error(job.error);
        if(job.status==='cancelled'){status.textContent='Preklicano. Začasne datoteke se čistijo.';break;}
        status.textContent=job.status==='queued'?'Čakanje na obdelavo …':'Preverjanje in pretvarjanje …';
        await new Promise(resolve=>setTimeout(resolve,400));
      }
    }catch(error){status.textContent='Ni shranjeno: '+error.message;}
    finally{busy=false;submit.disabled=false;cancel.hidden=true;jobUrl=null;}
  });
});
document.querySelectorAll('[data-restore-media]').forEach((button)=>{
  button.addEventListener('click',async()=>{
    const response=await fetch(button.dataset.restoreMedia,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({expected:'trash'})});
    const result=await response.json();if(response.ok)window.RodWorkspace ? await window.RodWorkspace.refresh() : location.reload();else alert(result.error);
  });
});
document.querySelectorAll('[data-profile-editor]').forEach((form)=>{
  const image=form.querySelector('[data-crop-image]'),box=form.querySelector('[data-crop-box]');
  const width=Number(form.dataset.width),height=Number(form.dataset.height);
  const profiles=JSON.parse(form.querySelector('[data-profiles]').textContent);
  const status=form.querySelector('[data-profile-status]');
  let coords,drag=null;
  function update(){
    const size=Math.max(1,Math.round(Math.min(width,height)*Number(form.elements.crop_size.value)/100));
    const x1=Math.round((width-size)*Number(form.elements.crop_x.value)/100),y1=Math.round((height-size)*Number(form.elements.crop_y.value)/100);
    coords={x1,x2:x1+size,y1,y2:y1+size};
    box.style.left=(x1/width*100)+'%';box.style.top=(y1/height*100)+'%';box.style.width=(size/width*100)+'%';box.style.height=(size/height*100)+'%';
  }
  form.querySelectorAll('[type=range]').forEach(input=>input.addEventListener('input',update));
  image.addEventListener('load',update);update();
  box.addEventListener('pointerdown',(event)=>{event.preventDefault();drag={x:event.clientX,y:event.clientY,x1:coords.x1,y1:coords.y1};box.setPointerCapture(event.pointerId);});
  box.addEventListener('pointermove',(event)=>{
    if(!drag)return;const bounds=image.getBoundingClientRect(),size=coords.x2-coords.x1;
    const x1=Math.max(0,Math.min(width-size,drag.x1+(event.clientX-drag.x)*width/bounds.width));
    const y1=Math.max(0,Math.min(height-size,drag.y1+(event.clientY-drag.y)*height/bounds.height));
    form.elements.crop_x.value=width===size?0:x1/(width-size)*100;form.elements.crop_y.value=height===size?0:y1/(height-size)*100;update();
  });
  box.addEventListener('pointerup',()=>{drag=null;});box.addEventListener('pointercancel',()=>{drag=null;});
  form.elements.person_id.addEventListener('change',()=>{
    const current=profiles[form.elements.person_id.value];
    if(current && current.media_id===form.dataset.media){
      const size=current.x2-current.x1;form.elements.crop_size.value=size/Math.min(width,height)*100;
      form.elements.crop_x.value=width===size?0:current.x1/(width-size)*100;form.elements.crop_y.value=height===size?0:current.y1/(height-size)*100;update();
    }
  });
  form.addEventListener('submit',async(event)=>{
    event.preventDefault();const person=form.elements.person_id.value;if(!person)return;
    const expected=profiles[person]?Object.fromEntries(['media_id','x1','x2','y1','y2'].map(k=>[k,profiles[person][k]])):null;
    const endpoint=form.dataset.endpoint.replace('/people/1/profile','/people/'+person+'/profile');
    try{
      status.textContent='Shranjujem …';const response=await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({media_id:form.dataset.media,...coords,expected})});const result=await response.json();
      if(!response.ok){status.textContent=result.error;return;}
      profiles[person]=result.after;status.textContent='Profilna fotografija je shranjena.';if(form.dataset.manualSave==='true')window.RodWorkspace?.flashSaved(form);
    }catch{status.textContent='Ni shranjeno. Preveri povezavo in poskusi znova.';}
  });
});
