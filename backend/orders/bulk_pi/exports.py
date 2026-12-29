"""Render the established company invoice grid without a reference workbook."""
from backend.common.currencies import currency_symbol
import base64
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image as PILImage
import xlsxwriter
from xlsxwriter.utility import xl_rowcol_to_cell
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle, Image, LongTable, PageBreak, NextPageTemplate

from backend.orders.normal_pi.exports import section_borders, rich_required, fonts, inr_font, _font_lock, office_address_pdf, office_address_png, legal_notice_pdf, merge_export_words, merge_delivery_terms_export, ensure_export_gst, place_export_gst, excel_number
from backend.orders.bulk_pi.layout import layout, terms, quantity_summary, annexure_section, ANNEXURE_WIDTHS, annexure_words, WIDTHS
from backend.orders.terms_config import RETURN_POLICY_LABEL, RETURN_POLICY_URL


def asset(doc,name):
    return BytesIO(base64.b64decode(doc['assets'][name]))


def clip_workbook_header(raw):
    """Keep the complete header artwork in the workbook."""
    return raw

def pdf(doc):
    regular,bold=fonts()
    output=BytesIO();width,height=A4;margin=12*mm;usable=width-2*margin
    model=merge_delivery_terms_export(merge_export_words(place_export_gst(ensure_export_gst(layout(doc),doc),doc)));weights=model['widths'];columns=[usable*w/sum(weights) for w in weights]
    def image(name,w):
        data=asset(doc,name)
        with PILImage.open(data) as im:h=w*im.height/im.width
        data.seek(0);return Image(data,width=w,height=h)
    header=image('header.png',usable)
    header_height=header.drawHeight
    def first_page(canvas,document):
        canvas.saveState()
        header.drawOn(canvas,margin,height-margin-header.drawHeight)
        canvas.restoreState()
    bottom=margin+16
    class FinalPageNoticeCanvas(Canvas):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            self.saved_pages=[]

        def showPage(self):
            self.saved_pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            pages=self.saved_pages
            for index,state in enumerate(pages):
                self.__dict__.update(state)
                if index==len(pages)-1:
                    style=ParagraphStyle('final_legal_notice',fontName=regular,fontSize=8,
                                         leading=10,alignment=1,textColor=colors.HexColor('#333333'))
                    notice=legal_notice_pdf(model['legal_notice'],usable,style)
                    notice.wrap(usable,100)
                    notice.drawOn(self,margin,margin)
                super().showPage()
            super().save()
    def frame(top,name):
        return Frame(margin,bottom,usable,top-bottom,id=name,
                     leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0)
    story=[]
    symbol=currency_symbol(doc['currency'])
    annexure_scale=usable/(sum(w*7+5 for w in ANNEXURE_WIDTHS)*.75)
    annex_regular,annex_bold=regular,bold
    for font_path,bold_path in [(Path('C:/Windows/Fonts/times.ttf'),Path('C:/Windows/Fonts/timesbd.ttf'))]:
        if font_path.is_file() and bold_path.is_file():
            with _font_lock:
                if 'PIAnnexure' not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont('PIAnnexure',str(font_path)))
                    pdfmetrics.registerFont(TTFont('PIAnnexureBold',str(bold_path)))
            annex_regular,annex_bold='PIAnnexure','PIAnnexureBold'
    def paragraph(cell,available_width):
        kind=cell['style'];text=cell.get('display_text',cell['text'])
        is_bold=kind in ('bold','head','bank_title','warning','final_term','title','bold_amount','bold_center','annexure_title')
        size=12 if kind=='title' else 7 if kind in ('terms','final_term') else 8
        alignment=1 if cell.get('center') or cell.get('free') or cell.get('total_cell') or 'amount' in kind or cell.get('accounting') or kind in ('title','head','center','bold_center','annexure_title') else 0
        face=bold if is_bold else regular
        if cell.get('annexure'):
            face=annex_bold if is_bold else annex_regular
            size=12*annexure_scale
            if kind=='annexure_title':face=bold
        if cell.get('total_cell'):alignment=1
        if (cell.get('field') or '').endswith('.item_condition'):
            # Shrink a word such as 'Refurbished' only when the narrow column
            # would otherwise break it in the middle.
            widest=max((pdfmetrics.stringWidth(word,face,size) for word in text.split()),default=0)
            if widest>available_width-.5:size=max(5,size*(available_width-.5)/widest)
        style=ParagraphStyle('cell',fontName=face,fontSize=size,
            leading=size+2,alignment=alignment,textColor=colors.red if kind=='warning' else colors.black)
        if cell.get('accounting') and not cell.get('total_cell'):
            amount=format(Decimal(text),',.2f')
            if str(doc['currency']).upper()=='INR':
                glyph_font=inr_font(is_bold)
                return Paragraph(f'<font name="{glyph_font}">{escape(symbol)}</font> {amount}',style)
            return Paragraph(escape(symbol+' '+amount),style)
        if cell.get('accounting'):
            text=format(Decimal(text),',.2f')
            if str(doc['currency']).upper()=='INR':
                glyph_font=inr_font(is_bold)
                return Paragraph(f'<font name="{glyph_font}">{escape(symbol)}</font> {text}',style)
        if 'uom' in cell:text+=' '+cell['uom']
        if 'amount' in kind and not cell.get('free'):
            if str(doc['currency']).upper()=='INR':
                glyph_font=inr_font(is_bold)
                amount=format(Decimal(text),',.2f')
                return Paragraph(f'<font name="{glyph_font}">{escape(symbol)}</font> {amount}',style)
            text=symbol+' '+text
        content=escape(text).replace('\n','<br/>')
        if kind in ('terms','final_term') and RETURN_POLICY_LABEL in text:
            content=content.replace(RETURN_POLICY_LABEL, f'<link href="{RETURN_POLICY_URL}" color="#0563C1">{RETURN_POLICY_LABEL}</link>')
        if cell.get('party') and cell.get('field') in ('delivery.consignee_text','delivery.buyer_text'):
            content=content.replace('*required','<font color="#dc2626">*required</font>')
        if kind=='bank_title':content='<u width="0.5">'+content+'</u>'
        return Paragraph(content,style)
    def physical_rows(rows,section_columns):
        # ReportLab cannot split a very tall cell across merged columns. Split
        # its paragraph first, keeping the original text, style and column grid.
        result=[]
        for row in rows:
            chunks=[]
            for cell in row:
                w=sum(section_columns[cell['col']:cell['col']+cell['span']])-6
                pending=[paragraph(cell,w)];parts=[]
                while pending:
                    part=pending.pop(0)
                    if part.wrap(w,10000)[1]>160:
                        split=part.split(w,160)
                        if len(split)>1:pending=split+pending;continue
                    parts.append(part)
                chunks.append(parts)
            for index in range(max(map(len,chunks))):
                result.append([{**cell,'_paragraph':parts[index] if index<len(parts) else Paragraph('',ParagraphStyle('blank',fontName=regular,fontSize=10))}
                    for cell,parts in zip(row,chunks)])
        return result
    def append_sections(sections):
        for section in sections:
            section_weights=section.get('widths',weights)
            section_columns=[usable*w/sum(section_weights) for w in section_weights]
            rows=[];commands=[];heights=[];total_commands=[]
            for index,source in enumerate(physical_rows(section['rows'],section_columns)):
                row=['']*len(section_columns);min_height=12
                for cell in source:
                    col,span=cell['col'],cell['span'];kind=cell['style']
                    content=cell['_paragraph'];row[col]=content
                    end_row=index+cell.get('rowspan',1)-1
                    if span>1 or end_row>index:commands.append(('SPAN',(col,index),(col+span-1,end_row)))
                    if section.get('annexure') and index != 0:
                        commands.append(('LINEBELOW',(col,end_row),(col+span-1,end_row),.6,colors.black))
                    if cell.get('total_cell'):
                        total_commands.extend([('BOX',(col,index),(col+span-1,end_row),.6,colors.black),
                                               ('VALIGN',(col,index),(col+span-1,end_row),'MIDDLE')])
                    if cell.get('bottom_aligned'):commands.append(('VALIGN',(col,index),(col+span-1,index),'BOTTOM'))
                    if section['name']!='title' and not (section.get('annexure') and index==0) and not cell.get('open_left'):commands.append(('LINEBEFORE',(col,index),(col,index),1.2 if col==0 else .6,colors.black))
                    if section['name']!='title' and not (section.get('annexure') and index==0) and not cell.get('open_right'):commands.append(('LINEAFTER',(col+span-1,index),(col+span-1,index),1.2 if col+span==len(section_columns) else .6,colors.black))
                    if kind=='warning':commands.append(('BACKGROUND',(col,index),(col+span-1,index),colors.yellow))
                    if kind=='final_term':commands.append(('BACKGROUND',(col,index),(col+span-1,index),colors.HexColor('#FFF2CC')))
                    if section['name']!='title' and not (section.get('annexure') and index==0) and cell.get('line_top'):commands.append(('LINEABOVE',(col,index),(col+span-1,index),.6,colors.black))
                    if section['name']!='title' and cell.get('line_bottom'):commands.append(('LINEBELOW',(col,index),(col+span-1,index),.6,colors.black))
                    _,h=content.wrap(sum(section_columns[col:col+span])-6,10000)
                    min_height=max(min_height,h+3)
                    if cell.get('header_metadata'):min_height=max(min_height,h+3)
                if section['name']=='parties' and index==1:min_height=max(min_height,24)
                if section['name']=='parties' and index==3:min_height=max(min_height,24)
                if section['name']=='items' and index>0:
                    min_height=max(min_height,85 if len(section['rows'])==2 else 19)
                    if len(section['rows'])==2:commands.append(('VALIGN',(0,index),(-1,index),'MIDDLE'))
                if section['name']=='annexure':
                    reference_height=22.5 if index==0 else 36 if index==1 else 40.9 if any(c.get('calculated')=='annexure_amount_in_words' for c in source) else 21.95 if any((c.get('field') or '').startswith('lines.') for c in source) else 14.1
                    min_height=max(min_height,reference_height*annexure_scale)
                    commands.append(('VALIGN',(0,index),(-1,index),'MIDDLE'))
                rows.append(row);heights.append(min_height)
            table=LongTable(rows,colWidths=section_columns,rowHeights=heights,
                repeatRows=2 if section['name']=='annexure' else 1 if section['name']=='items' else 0,splitInRow=1,hAlign='LEFT')
            table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),
                ('LEFTPADDING',(0,0),(-1,-1),3),('RIGHTPADDING',(0,0),(-1,-1),3),
                ('TOPPADDING',(0,0),(-1,-1),1.5),('BOTTOMPADDING',(0,0),(-1,-1),1.5),
                *[rule for rule in section_borders(section['name'])
                  if not (section['name']=='annexure' and rule[0] in ('LINEABOVE','LINEBEFORE','LINEAFTER'))],*commands,*total_commands,
                *([('LINEBELOW',(0,0),(-1,0),.6,colors.black)] if section['name']=='items' else []),
                *([('LINEABOVE',(0,-1),(-1,-1),.6,colors.black)] if section['name']=='bank' else []),
                *([('LINEAFTER',(-1,0),(-1,0),1.2,colors.black),
                   ('LINEBELOW',(0,0),(-1,0),1.2,colors.black),
                   ('LINEBEFORE',(0,1),(0,-1),1.2,colors.black),
                   ('LINEAFTER',(-1,1),(-1,-1),1.2,colors.black),
                   ('LINEABOVE',(0,1),(-1,1),.6,colors.black)] if section['name']=='annexure' else [])]))
            story.append(table)
    append_sections([section for section in model['sections'] if not section.get('annexure')])
    footer_rows=[[image('payment_options.jpg',usable*.43),image('signature.png',usable*.43)]]
    if model['shipping_notice']:
        footer_rows.append([Paragraph(escape(model['shipping_notice']),ParagraphStyle(
            'shipping_notice',fontName=bold,fontSize=8,leading=10,
            textColor=colors.red)),''])
    footer_block=Table(footer_rows,colWidths=[usable*.5]*2,splitByRow=0,hAlign='LEFT')
    footer_block.setStyle(TableStyle([
        *([('SPAN',(0,1),(1,1)),('BACKGROUND',(0,1),(-1,1),colors.yellow)]
          if model['shipping_notice'] else []),
        ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
        ('LEFTPADDING',(0,0),(-1,-1),6),
        ('RIGHTPADDING',(0,0),(-1,-1),6),
        ('TOPPADDING',(0,0),(-1,-1),5),
        ('BOTTOMPADDING',(0,0),(-1,-1),5),
        ('LINEBEFORE',(0,0),(0,-1),1.2,colors.black),
        ('LINEAFTER',(-1,0),(-1,-1),1.2,colors.black),
        ('LINEABOVE',(0,0),(-1,0),.6,colors.black),
        ('LINEBELOW',(0,-1),(-1,-1),1.2,colors.black),
        *([('LINEABOVE',(0,1),(-1,1),.6,colors.black)] if model['shipping_notice'] else [])]))
    story.append(footer_block)
    story.append(Spacer(1, 6))
    story.append(office_address_pdf(model['office_addresses'], usable))
    story.append(Spacer(1, 8))
    story.extend([NextPageTemplate('Annexure'), PageBreak()])
    append_sections([section for section in model['sections'] if section.get('annexure')])
    annexure_footer=Table([[image('payment_options.jpg',usable*.46),image('signature.png',usable*.44)]],
                          colWidths=[usable*.5]*2,splitByRow=0)
    annexure_footer.setStyle(TableStyle([
        ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
        ('LINEBEFORE',(0,0),(0,-1),1.2,colors.black),
        ('LINEAFTER',(-1,0),(-1,-1),1.2,colors.black),
        ('LINEABOVE',(0,0),(-1,0),.6,colors.black),
        ('LINEBELOW',(0,-1),(-1,-1),1.2,colors.black),
        ('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6),
        ('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
    story.append(annexure_footer)
    # The cover and annexure remain separate intended pages. Grow their shared
    # page size to fit the taller one; never shrink text or let content spill.
    page_break_index=next(index for index,flowable in enumerate(story) if isinstance(flowable,PageBreak))
    cover_height=sum(flowable.wrap(usable,1000000)[1] for flowable in story[:page_break_index])
    annexure_height=sum(flowable.wrap(usable,1000000)[1] for flowable in story[page_break_index+1:])
    height=max(A4[1],max(cover_height,annexure_height)+2*margin+header_height+24)
    document=BaseDocTemplate(output,pagesize=(width,height),
        title='Proforma Invoice '+doc['reference'],author=doc['company']['seller'][0])
    document.addPageTemplates([
        PageTemplate(id='First',frames=frame(height-margin-header_height-2,'first'),onPage=first_page,autoNextPageTemplate='Later'),
        PageTemplate(id='Later',frames=frame(height-margin,'later')),
        PageTemplate(id='Annexure',frames=frame(height-margin-header_height-2,'annexure'),onPage=first_page)])
    document.build(story,canvasmaker=FinalPageNoticeCanvas)
    return output.getvalue()


def xlsx(doc):
    output=BytesIO();book=xlsxwriter.Workbook(output,{'in_memory':True,'strings_to_formulas':False,'strings_to_urls':False})
    sheet=book.add_worksheet('Proforma Invoice');sheet.hide_gridlines(2)
    sheet.ignore_errors({'number_stored_as_text':'A1:K1048576'})
    sheet.set_paper(9);sheet.set_portrait();sheet.set_margins(.47,.47,.47,.47)
    model=merge_delivery_terms_export(merge_export_words(place_export_gst(ensure_export_gst(layout(doc),doc),doc)))
    for index,width in enumerate(model['widths']):sheet.set_column(index,index,width)
    formats={};format_values={}
    symbol=currency_symbol(doc['currency'])
    for kind in ('','bold','head','bank_title','warning','final_term','title','center','amount','bold_amount','terms','date_label'):
        values={'font_name':'Times New Roman','font_size':16 if kind=='title' else 9 if kind in ('terms','final_term') else 11,
            'font_color':'#FF0000' if kind=='warning' else '#000000','text_wrap':True,'valign':'top',
            'left':1,'right':1,'top':0,'bottom':0,'border_color':'#000000',
            'bold':kind in ('bold','head','bank_title','warning','final_term','title','bold_amount')}
        if kind=='bank_title':values['underline']=1
        if kind=='warning':values['bg_color']='#FFFF00'
        if kind=='final_term':values['bg_color']='#FFF2CC'
        if kind=='date_label':values['text_wrap']=False
        if kind in ('title','head','center'):values['align']='center'
        if 'amount' in kind:values.update(align='center',num_format='"'+symbol+'" #,##0.00')
        format_values[kind]=values
        formats[kind]=book.add_format(values)
    required_format=book.add_format({**format_values[''],'font_color':'#dc2626'})
    def image(name,row,col,w,h,x_offset=4,y_offset=3):
        data=asset(doc,name)
        with PILImage.open(data) as im:
            scale=w/im.width if name=='header.png' else min(w/im.width,h/im.height)
            dpi=im.info.get('dpi',(96,96))
        data.seek(0);sheet.insert_image(row,col,name,{'image_data':data,'x_scale':scale*dpi[0]/96,'y_scale':scale*dpi[1]/96,'x_offset':x_offset,'y_offset':y_offset,'object_position':1})
    def office_address_image(row):
        data=office_address_png(model['office_addresses'],sum(int(width*7+5) for width in model['widths']))
        with PILImage.open(data) as address_image:
            row_height=address_image.height*.375/5
        data.seek(0)
        sheet.insert_image(row,0,'office-addresses.png',{'image_data':data,'x_scale':.5,'y_scale':.5,'x_offset':4,'y_offset':5,'object_position':1})
        return row_height
    for row in range(7):
        sheet.set_row(row,24)
    image('header.png',0,0,950,125)
    row_index=7
    coordinates={};formula_cells=[]
    import textwrap
    for section in (section for section in model['sections'] if not section.get('annexure')):
        for index,row in enumerate(section['rows']):
            # Split very long cell contents over physical rows: Excel caps row
            # height at 409pt. Every character remains printable and editable.
            chunks=[]
            for cell in row:
                value=cell.get('display_text',cell['text'])
                if 'uom' in cell:value+=' '+cell['uom']
                chars=max(4,int(sum(model['widths'][cell['col']:cell['col']+cell['span']])*1.1))
                wrapped=[part for line in value.split('\n') for part in (textwrap.wrap(line,chars) or [''])]
                chunks.append([wrapped[offset:offset+20] for offset in range(0,len(wrapped),20)])
            for chunk_index in range(max(map(len,chunks))):
                height=16 if section['name']=='header' else 18
                for cell,parts in zip(row,chunks):
                    lines=parts[chunk_index] if chunk_index<len(parts) else ['']
                    value='\n'.join(lines);col=cell['col'];end=col+cell['span']-1
                    top=(section['name']!='title' and ((index==0 and chunk_index==0 and not (section['name']=='bank' and col>=8)) or (section['name']=='bank' and index==len(section['rows'])-1 and chunk_index==0)
                         or (cell.get('line_top') and chunk_index==0)))
                    bottom=(section['name']!='title' and ((index==len(section['rows'])-1 and chunk_index==max(map(len,chunks))-1 and not (section['name']=='items' and col>=8)) or cell['style']=='head'
                            or (cell.get('line_bottom') and chunk_index==len(parts)-1)))
                    single_item_cell=section['name']=='items' and index>0 and len(section['rows'])==2
                    center_money='amount' in cell['style']
                    center_cell=bool(cell.get('center') or cell.get('free'))
                    key=(cell['style'],col,end,section['name']=='header' and index==0,top,bottom,cell.get('open_left',False),cell.get('open_right',False),cell.get('bottom_aligned',False),single_item_cell,center_money,center_cell)
                    if key not in formats:
                        style_values={**format_values[cell['style']],'top':(2 if section['name']=='header' and index==0 else 1) if top else 0,'bottom':1 if bottom else 0,
                            'left':0 if section['name']=='title' or cell.get('open_left') else 2 if col==0 else 1,
                            'right':0 if section['name']=='title' or cell.get('open_right') else 2 if end==10 else 1,
                            'valign':'bottom' if cell.get('bottom_aligned') else 'vcenter' if single_item_cell else 'top'}
                        if center_money:
                            style_values.update(align='center',num_format='"'+symbol+'" #,##0.00')
                        if center_cell:style_values['align']='center'
                        formats[key]=book.add_format(style_values)
                    fmt=formats[key]
                    path=cell.get('calculated') or cell.get('field')
                    if chunk_index==0 and path:coordinates[path]=xl_rowcol_to_cell(row_index,col)
                    quantity=(cell.get('field') or '').endswith('.quantity')
                    if quantity:
                        fmt=book.add_format({**format_values[cell['style']],'num_format':'0 "'+cell.get('uom','PCs')+'"',
                            'top':(2 if section['name']=='header' and index==0 else 1) if top else 0,'bottom':1 if bottom else 0,
                            'left':0 if cell.get('open_left') else 2 if col==0 else 1,
                            'right':0 if cell.get('open_right') else 2 if end==10 else 1,
                            'valign':'vcenter' if single_item_cell else 'top'})
                    field=cell.get('field') or ''
                    number=(cell.get('numeric') or field in ('shipping_charges','bank_charges') or quantity or field.endswith('.unit_price')) and chunk_index==0 and not cell.get('free')
                    if cell['span']>1:sheet.merge_range(row_index,col,row_index,end,'',fmt)
                    if number:
                        decimal=Decimal(cell['text'])
                        if excel_number(decimal) is not None:sheet.write_number(row_index,col,excel_number(decimal),fmt)
                        else:sheet.write_string(row_index,col,symbol+' '+cell['text'],fmt)
                    elif cell.get('party') and cell.get('field') in ('delivery.consignee_text','delivery.buyer_text'):
                        rich_required(sheet,row_index,col,value,fmt,required_format)
                    elif cell['style'] in ('terms','final_term') and RETURN_POLICY_LABEL in value:
                        link_fmt=book.add_format({**style_values,'font_color':'#0563C1','underline':0})
                        sheet.write_url(row_index,col,RETURN_POLICY_URL,link_fmt,value)
                    elif section['name']=='items' and col==0 and value.isdecimal():sheet.write_number(row_index,col,int(value),fmt)
                    else:sheet.write_string(row_index,col,value,fmt)
                    if chunk_index==0 and (cell.get('calculated') in ('subtotal','goods_total','tax','grand_total') or (cell.get('calculated') or '').endswith('.line_total')):
                        formula_cells.append((row_index,col,fmt,cell['calculated'],cell['text']))
                    height=max(height,len(lines)*(14 if cell['style'] in ('terms','final_term') else 16)+3)
                    if cell.get('header_metadata'):height=max(height,len(lines)*16+2)
                if section['name']=='parties' and index==1:height=max(height,36)
                if section['name']=='parties' and index==3:height=max(height,32)
                if section['name']=='items' and index>0 and len(section['rows'])==2:height=max(height,85)
                if section['name']=='title':height=max(height,32)
                sheet.set_row(row_index,min(409,height));row_index+=1
    footer_start=row_index
    left_footer_width=sum(int(width*7+5) for width in model['widths'][:5])
    right_footer_width=sum(int(width*7+5) for width in model['widths'][5:])
    image('payment_options.jpg',footer_start,0,left_footer_width*.9,120)
    image('signature.png',footer_start,5,right_footer_width*.8,120)
    for offset in range(5):
        row=footer_start+offset;top=offset==0;bottom_edge=(1 if model['shipping_notice'] else 2) if offset==4 else 0
        left=book.add_format({'left':2,'top':1 if top else 0,'bottom':bottom_edge,'border_color':'#000000'})
        right=book.add_format({'right':2,'top':1 if top else 0,'bottom':bottom_edge,'border_color':'#000000'})
        edge=book.add_format({'top':1 if top else 0,'bottom':bottom_edge,'border_color':'#000000'})
        sheet.set_row(row,20)
        for col in range(11):sheet.write_blank(row,col,None,left if col==0 else right if col==10 else edge)
    row_index=footer_start+5
    if model['shipping_notice']:
        notice_format=book.add_format({'font_name':'Times New Roman','font_size':9,'bold':True,
            'font_color':'#FF0000','bg_color':'#FFFF00','text_wrap':True,'valign':'vcenter',
            'left':2,'right':2,'top':1,'bottom':2,'border_color':'#000000'})
        sheet.merge_range(row_index,0,row_index,10,model['shipping_notice'],notice_format)
        sheet.set_row(row_index,36);row_index+=1
    address_row=row_index
    row_height=office_address_image(address_row)
    for offset in range(5):sheet.set_row(address_row+offset,row_height)
    row_index=address_row+5
    sheet.print_area(0,0,row_index-1,10);sheet.set_footer('&CPage &P of &N')
    annexure_start = row_index + 3
    for gap_row in range(row_index, annexure_start):
        sheet.set_row(gap_row, 15)
    sheet.set_h_pagebreaks([annexure_start])
    annexure_subtotal = write_annexure(book, doc, coordinates, sheet, annexure_start, model['legal_notice'], image)
    for row,col,fmt,path,cached in formula_cells:
        if path.endswith('.line_total'):
            prefix=path.rsplit('.',1)[0]
            formula=f'=ROUND({coordinates[prefix+".quantity"]}*{coordinates[prefix+".unit_price"]},2)'
            line=doc['totals']['lines'][int(prefix.split('.')[1])]
            if not line.get('net_unit_price'):
                formula+='-'+line.get('discount_amount','0.00')
        elif path in ('subtotal','goods_total'):
            formula='='+annexure_subtotal
            if path=='goods_total':formula+='+'+doc['totals'].get('summary_discount','0.00')
        elif path=='tax':formula=f'=ROUND(({coordinates["subtotal"]}+N({coordinates["shipping_charges"]})+{coordinates.get("bank_charges","0")})*{doc["totals"]["tax_rate"]},2)'
        else:formula=f'=ROUND({coordinates["subtotal"]}+N({coordinates["shipping_charges"]})+{coordinates.get("bank_charges","0")}+{coordinates.get("tax","0")},2)'
        sheet.write_formula(row,col,formula,fmt,float(Decimal(cached)))
    book.set_calc_mode('auto')
    book.close();return clip_workbook_header(output.getvalue())




def write_annexure(book, doc, cover_coordinates, sheet, start_row, legal_notice, insert_image):
    """Append the six-column annexure below the cover on the same sheet."""
    import textwrap
    model = annexure_section(doc)
    merge_export_words({'sections':[model]})
    # Merge existing cover columns to retain both grids' column boundaries.
    columns = [0, 1, 5, 6, 8, 9, 11]
    base = {'font_name':'Times New Roman','font_size':12,'border':1,
            'text_wrap':True,'valign':'vcenter','border_color':'#000000'}
    symbol = currency_symbol(doc['currency'])
    formats = {}
    def fmt(cell):
        kind = cell['style']
        key = (kind,cell['col'],cell.get('accounting',False),cell.get('total_cell',False),cell.get('nowrap',False),cell.get('uom'))
        if key not in formats:
            options = {**base,'left':2 if cell['col']==0 else 1,
                       'right':2 if cell['col']==5 or cell['span']==6 else 1}
            if kind in ('bold','bold_center','bold_amount','head','annexure_title'):
                options['bold']=True
            if kind in ('head','center','bold_center','annexure_title'):
                options['align']='center'
            if kind=='annexure_title':
                options.update(font_name='Arial',font_size=12,valign='vcenter',border=0,left=0,right=2,top=0,bottom=2)
            if cell.get('accounting'):
                options.update(num_format='"'+symbol+'" #,##0.00',align='center')
            if cell.get('total_cell'):
                options.update(align='center')
                if cell.get('accounting'):
                    options['num_format']='"'+symbol+'" #,##0.00'
            if cell.get('uom'):
                options['num_format'] = '0 "'+cell['uom']+'"'
            formats[key]=book.add_format(options)
        return formats[key]
    header_width=sum(width*7+5 for width in WIDTHS)
    for row in range(start_row, start_row+7):
        sheet.set_row(row,24)
        for col in range(11):
            edge=book.add_format({'top':2 if row==start_row else 0,'left':2 if col==0 else 0,
                                 'right':2 if col==10 else 0})
            sheet.write_blank(row,col,None,edge)
    insert_image('header.png',start_row,0,header_width-12,125,x_offset=6,y_offset=4)
    row=start_row+7
    item_rows=[]
    summary=None
    for index,source in enumerate(model['rows']):
        if source[0]['span']==6:
            sheet.merge_range(row,0,row,10,source[0]['text'],fmt(source[0]))
            sheet.set_row(row,model['row_heights'][index]);row+=1;continue
        description=next((cell for cell in source if cell.get('field','') and cell['field'].endswith('.description')),None)
        if description:
            wrapped=[part for raw in description['text'].splitlines() for part in (textwrap.wrap(raw,53) or [''])] or ['']
            chunks=[wrapped[i:i+20] for i in range(0,len(wrapped),20)]
        else:
            chunks=[None]
        for chunk_index,chunk in enumerate(chunks):
            for cell in source:
                logical_col=cell['col'];col=columns[logical_col]
                end_col=columns[logical_col+cell.get('span',1)]-1
                value=cell['text'];style=fmt(cell)
                if cell.get('rowspan',1)>1 or end_col>col:
                    sheet.merge_range(row,col,row+cell.get('rowspan',1)-1,end_col,'',style)
                if chunk_index:
                    sheet.write_string(row,col,'\n'.join(chunk) if logical_col==1 else '',style)
                    continue
                if description and logical_col==1:value='\n'.join(chunk)
                if cell.get('field') and cell['field'].endswith('.quantity'):
                    sheet.write_number(row,col,float(Decimal(value)),style)
                elif cell.get('accounting'):
                    if cell.get('field') and cell['field'].endswith('.unit_price'):
                        sheet.write_number(row,col,float(Decimal(value)),style)
                    elif cell.get('field') and cell['field'].endswith('.line_total'):
                        quantity=xl_rowcol_to_cell(row,columns[3])
                        price=xl_rowcol_to_cell(row,columns[4])
                        line=doc['totals']['lines'][int(cell['field'].split('.')[1])]
                        deduction='0.00' if line.get('net_unit_price') else line.get('discount_amount','0.00')
                        sheet.write_formula(row,col,f'=ROUND({quantity}*{price},2)-{deduction}',style,float(Decimal(value)))
                        item_rows.append(row)
                    elif cell.get('calculated')=='subtotal':
                        summary=xl_rowcol_to_cell(row,col)
                        refs=','.join(xl_rowcol_to_cell(r,columns[5]) for r in item_rows)
                        sheet.write_formula(row,col,'=ROUND(SUM('+refs+'),2)-'+doc['totals'].get('summary_discount','0.00'),style,float(Decimal(value)))
                    elif cell.get('calculated')=='grand_total':
                        sheet.write_formula(row,col,"='Proforma Invoice'!"+cover_coordinates['grand_total'],style,float(Decimal(value)))
                    else:
                        path=cell.get('calculated')
                        if path in ('shipping','tax','bank_charges'):
                            key='shipping_charges' if path=='shipping' else path
                            sheet.write_formula(row,col,"='Proforma Invoice'!"+cover_coordinates[key],style,float(Decimal(value)))
                        else:sheet.write_number(row,col,float(Decimal(value)),style)
                else:
                    sheet.write_string(row,col,value,style)
            wrapped_lines=1
            for cell in source:
                value=str(cell.get('display_text',cell.get('text','')))
                if cell.get('uom'):value+=' '+cell['uom']
                width=max(1,int(ANNEXURE_WIDTHS[cell['col']]*cell.get('span',1)))
                wrapped_lines=max(wrapped_lines,sum(max(1,len(textwrap.wrap(line,width,
                    break_long_words=False,break_on_hyphens=False)))
                    for line in value.splitlines() or ['']))
            amount_words_row=any(cell.get('calculated')=='annexure_amount_in_words' for cell in source)
            if amount_words_row:
                row_height=max(model['row_heights'][index],45)
            else:
                row_height=max(model['row_heights'][index],len(chunk)*14 if chunk else 0,
                               wrapped_lines*15+6)
            sheet.set_row(row,row_height)
            row+=1
    # Keep payment and signatures framed, with the system notice below the frame.
    for offset in range(5):
        top=offset==0;bottom_edge=offset==4
        left=book.add_format({'left':2,'top':1 if top else 0,'bottom':2 if bottom_edge else 0,'border_color':'#000000'})
        right=book.add_format({'right':2,'top':1 if top else 0,'bottom':2 if bottom_edge else 0,'border_color':'#000000'})
        edge=book.add_format({'top':1 if top else 0,'bottom':2 if bottom_edge else 0,'border_color':'#000000'})
        for col in range(11):sheet.write_blank(row+offset,col,None,left if col==0 else right if col==10 else edge)
        sheet.set_row(row+offset,20)
    left_footer_width=sum(int(width*7+5) for width in WIDTHS[:5])
    right_footer_width=sum(int(width*7+5) for width in WIDTHS[5:])
    insert_image('payment_options.jpg',row,0,left_footer_width*.9,120)
    insert_image('signature.png',row,5,right_footer_width*.8,120)
    legal=book.add_format({'font_name':'Times New Roman','font_size':8,'align':'center','valign':'vcenter','text_wrap':True})
    sheet.merge_range(row+5,0,row+5,10,legal_notice,legal)
    sheet.set_row(row+5,28)
    sheet.print_area(0,0,row+5,10)
    return summary
