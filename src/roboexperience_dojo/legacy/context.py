import json
def model_content(result):
    content=[]
    for item in result.content:
        if item.type=='text':content.append(dict(type='input_text',text=item.text))
        elif item.type=='image':content.append(dict(type='input_image',image_url=f'data:{item.mime_type};base64,{item.data}'))
    return content

def labeled_images(result):
    """Tool text already lives in function_call_output; retain image labels only."""
    content=model_content(result)
    out=[]
    for index,item in enumerate(content):
        if item['type']=='input_image':
            if index and content[index-1]['type']=='input_text':
                out.append(content[index-1])
            out.append(item)
    return out

def compact(initial, cycles):
    # Keep complete tool pairs, the two latest image groups, and the latest
    # live view even after several non-visual tools or historical-image reads.
    # Counting tool cycles as image groups used to discard the live view.
    images=[];latest_current=None
    for i,cycle in enumerate(cycles):
        for j,item in enumerate(cycle):
            content=item.get('content',[])
            if item.get('role')=='user' and any(c['type']=='input_image' for c in content):
                key=(i,j);images.append(key)
                if any(c['type']=='input_text' and c['text'].startswith('CURRENT ') for c in content):latest_current=key
    keep=set(images[-2:])
    if latest_current is not None:keep.add(latest_current)
    first=max(0,len(cycles)-8)
    out=list(initial)
    for i,cycle in enumerate(cycles):
        for j,item in enumerate(cycle):
            key=(i,j)
            if i<first and key not in keep:continue
            if key in images and key not in keep:continue
            item=json.loads(json.dumps(item))
            out.append(item)
    return out
