// Windows Presentation Foundation / .NET Framework. No WebView or network requests.
using System;
using System.IO;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Markup;
using System.Windows.Threading;
using Path = System.IO.Path;

public class Scene {
    public string id {get;set;}
    public string title {get;set;}
    public string group {get;set;}
    public string detail {get;set;}
    public string source {get;set;}
    public string credit {get;set;}
    public bool photoOnly {get;set;}
}

public sealed class Vistas : Window {
    const string Mint="#80E2C0", Light="#F1F6F6", Soft="#A1B2BC", Dim="#8497A3",
                 Ink="#0D171D", Panel="#13232C", Line="#273941";
    const string All="Tất cả", Star="Yêu thích", Cinema="Phim 4K";
    readonly HashSet<string> films=new HashSet<string>();
    static readonly string Root=AppDomain.CurrentDomain.BaseDirectory;
    static readonly string Assets=Path.Combine(Root,"vistas");
    static readonly JavaScriptSerializer Json=new JavaScriptSerializer();
    static readonly UTF8Encoding Utf8=new UTF8Encoding(false);
    static readonly ControlTemplate ButtonSkin=(ControlTemplate)XamlReader.Parse(
        @"<ControlTemplate xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' TargetType='Button'>
             <Border x:Name='b' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' CornerRadius='10'
                     Background='{TemplateBinding Background}' Padding='{TemplateBinding Padding}'
                     BorderBrush='{TemplateBinding BorderBrush}' BorderThickness='{TemplateBinding BorderThickness}'>
               <ContentPresenter VerticalAlignment='Center' HorizontalAlignment='{TemplateBinding HorizontalContentAlignment}'/>
             </Border>
             <ControlTemplate.Triggers>
               <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='b' Property='Opacity' Value='0.83'/></Trigger>
               <Trigger Property='IsPressed' Value='True'><Setter TargetName='b' Property='Opacity' Value='0.66'/></Trigger>
               <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='b' Property='BorderBrush' Value='#80E2C0'/></Trigger>
             </ControlTemplate.Triggers>
           </ControlTemplate>");
    readonly string path;
    readonly List<Scene> catalog;
    readonly Dictionary<string,BitmapSource> thumbs=new Dictionary<string,BitmapSource>();
    readonly HashSet<string> fav=new HashSet<string>();
    Dictionary<string,object> cfg;
    readonly TextBlock format=Text("",12,Dim,true);
    readonly Grid root=new Grid(), hero=new Grid();
    readonly StackPanel navigation=new StackPanel(), actions=new StackPanel();
    readonly TextBox search=new TextBox();
    readonly ScrollViewer list=new ScrollViewer();
    readonly UniformGrid cards=new UniformGrid{Columns=4};
    readonly TextBlock listTitle=Text("",19,Light,true), count=Text("",13,Dim), status=Text("",12,Mint,true);
    readonly StackPanel toolbar=Stack(true);
    readonly DispatcherTimer timer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(1)};
    List<Scene> visible;
    string category=All;
    Scene selected;
    long lastWrite;
    bool built;
    string current;
    BitmapSource heroImage;
    string heroId;
    readonly bool testing;
    public Vistas(string file,bool test){
        path=file; testing=test;
        var library=Path.Combine(Assets,"stills.json");
        if(!File.Exists(library))library=Path.Combine(Assets,"catalog.json");
        catalog=Json.Deserialize<List<Scene>>(File.ReadAllText(library));
        foreach(var s in catalog)
            if(File.Exists(Path.Combine(Root,"films",s.id+".mp4"))) films.Add(s.id);
        Read();
        current=Playing();
        selected=catalog.FirstOrDefault(x=>x.id==current)??catalog[0];
        Title="X-DevQueu   •   Phong cảnh";
        Width=1220; Height=842; MinWidth=960; MinHeight=690;
        WindowStartupLocation=WindowStartupLocation.CenterScreen;
        Background=B(Ink); Foreground=B(Light);
        Icon=BitmapDecoder.Create(new Uri(Path.Combine(Root,"Vistas.ico")),
            BitmapCreateOptions.PreservePixelFormat,BitmapCacheOption.OnLoad).Frames.OrderByDescending(b=>b.PixelWidth).First();
        FontFamily=new FontFamily("Segoe UI");
        UseLayoutRounding=true; SnapsToDevicePixels=true;
        TextOptions.SetTextFormattingMode(this,TextFormattingMode.Display);
        Content=root; root.Background=B(Ink);
        LayoutShell();
        built=true;
        Filter(true);
        timer.Tick+=delegate{
            string before=current;
            bool external=File.GetLastWriteTimeUtc(path).Ticks!=lastWrite;
            if(external) Read();
            current=Playing();
            if(external || current!=before) Filter(false);
            Label();
        };
        if(!testing) timer.Start();
        Closed+=delegate{timer.Stop();};
        PreviewKeyDown+=(o,e)=>{
            if(e.Key==Key.F && Keyboard.Modifiers==ModifierKeys.Control){search.Focus();search.SelectAll();e.Handled=true;}
            if(e.Key==Key.Escape && search.IsKeyboardFocused){search.Clear();Keyboard.ClearFocus();e.Handled=true;}
        };
    }
    T Get<T>(string key,T fallback){
        object value;
        return cfg.TryGetValue(key,out value)&&value is T?(T)value:fallback;
    }
    bool Still { get {return Get("desktopStill",false);} }
    void Read(){
        lastWrite=File.GetLastWriteTimeUtc(path).Ticks;
        cfg=File.Exists(path)?Json.Deserialize<Dictionary<string,object>>(File.ReadAllText(path)):new Dictionary<string,object>();
        if(cfg==null)throw new InvalidDataException("Không đọc được cấu hình.");
        fav.Clear();
        foreach(string s in Get("vistasFavorites","").Split(','))if(catalog.Any(x=>x.id==s))fav.Add(s);
    }
    static long Now(){return (long)(DateTime.UtcNow-new DateTime(1970,1,1)).TotalSeconds;}
    int Period(){return Math.Max(1,Math.Min(120,Get("natureMinutes",5)));}
    long Age(){return Math.Max(0,Now()-Get("natureEpoch",0));}
    bool Shuffle { get {return Get("natureShuffle",false);} }
    string Playing(){
        string mode=Get("natureScene","auto");
        if(mode!="cinema")return mode;
        // Only the widget advances this cursor so resuming from sleep never skips photos.
        if(Shuffle){
            var order=Get("natureOrder","").Split(',');
            int cursor=Get("natureOffset",0);
            if(cursor>=0 && cursor<order.Length && catalog.Any(x=>x.id==order[cursor]))return order[cursor];
        }
        var ids=Get("naturePlaylist","").Split(',').Where(s=>catalog.Any(x=>x.id==s)).Distinct().ToList();
        if(ids.Count==0)ids=catalog.Select(x=>x.id).ToList();
        long offset=(Shuffle?0:Age()/(Period()*60))+Get("natureOffset",0);
        return ids[(int)((offset%ids.Count+ids.Count)%ids.Count)];
    }
    void Label(){
        Scene item=catalog.FirstOrDefault(x=>x.id==current);
        string label=item==null?"Cảnh cổ điển":item.title;
        bool auto=Get("natureScene","auto")=="cinema";
        int period=60*Period();
        var wait=TimeSpan.FromSeconds(Shuffle?Math.Max(0,period-Age()):period-Age()%period);
        status.Text=(!Get("nature",true)&&!Get("natureDesktop",false))?"Đã tắt nền":
            label+(auto?"  ·  "+((int)wait.TotalMinutes).ToString("00")+":"+wait.Seconds.ToString("00"):"");
    }
    void Save(Action update){
        string tmp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
        try{
            Read();
            update();
            File.WriteAllText(tmp,Json.Serialize(cfg)+"\n",Utf8);
            if(File.Exists(path))File.Replace(tmp,path,null);
            else File.Move(tmp,path);
            lastWrite=File.GetLastWriteTimeUtc(path).Ticks;
            current=Playing();
            Filter(false);
        }catch(Exception err){
            if(testing)throw;
            MessageBox.Show(this,err.Message,"Không thể lưu",MessageBoxButton.OK,MessageBoxImage.Warning);
        }finally{if(File.Exists(tmp))File.Delete(tmp);}
    }
    void Favorite(Scene s){
        Save(delegate{
            if(!fav.Remove(s.id))fav.Add(s.id);
            cfg["vistasFavorites"]=String.Join(",",catalog.Where(x=>fav.Contains(x.id)).Select(x=>x.id));
        });
    }
    void Apply(bool rotate,int minutes,bool? shuffle=null){
        if(visible.Count==0)return;
        var ids=visible.Select(x=>x.id).ToList();
        Save(delegate{
            string list=rotate && ids.Count!=catalog.Count?String.Join(",",ids):"";
            bool mix=shuffle??Shuffle;
            bool keep=rotate && mix && Shuffle && Get("natureScene","")=="cinema" &&
                      list==Get("naturePlaylist","") && Get("natureOrder","")!="";
            if(!keep){
                cfg["natureOffset"]=Math.Max(0,ids.IndexOf(selected.id));
                cfg["natureOrder"]="";
            }
            cfg["natureShuffle"]=mix;
            cfg["natureScene"]=rotate?"cinema":selected.id;
            cfg["natureMinutes"]=minutes;
            cfg["natureEpoch"]=(int)Now();
            cfg["naturePlaylist"]=list;
            if(!Get("natureDesktop",false)&&!Get("nature",false))cfg["natureDesktop"]=true;
        });
    }
    static string Clean(string s){
        var chars=s.ToLowerInvariant().Replace('đ','d').Normalize(NormalizationForm.FormD);
        return new string(chars.Where(c=>CharUnicodeInfo.GetUnicodeCategory(c)!=UnicodeCategory.NonSpacingMark).ToArray());
    }
    void Filter(bool reset){
        if(!built)return;
        if(Still && category==Cinema) category=All;
        var query=Clean(search.Text.Trim());
        visible=catalog.Where(x=>(category==All || x.group==category ||
            (category==Cinema&&films.Contains(x.id)) || (category==Star&&fav.Contains(x.id))) &&
            Clean(x.title+" "+x.group+" "+x.detail).Contains(query)).ToList();
        if(visible.Count>0&&!visible.Contains(selected))selected=visible[0];
        if(reset)list.ScrollToTop();
        Sidebar(); Hero(); Gallery(); Tools(); Label();
    }
    void Choose(string name){
        category=name;
        built=false; search.Clear(); built=true;
        Filter(true);
    }
    void Step(int dir){
        if(visible.Count==0)return;
        int index=(visible.IndexOf(selected)+dir+visible.Count)%visible.Count;
        Select(visible[index]);
        var card=(FrameworkElement)cards.Children[index];
        card.BringIntoView();
    }
    void Select(Scene s){
        selected=s; Hero(); Gallery();
    }
    static SolidColorBrush B(string value){
        var b=new SolidColorBrush((Color)ColorConverter.ConvertFromString(value)); b.Freeze();return b;
    }
    static LinearGradientBrush Fade(string start,string end,double angle){
        return new LinearGradientBrush(B(start).Color,B(end).Color,angle);
    }
    static TextBlock Text(string text,double size,string color,bool bold=false){
        return new TextBlock{Text=text,FontSize=size,Foreground=B(color),VerticalAlignment=VerticalAlignment.Center,
            FontWeight=bold?FontWeights.SemiBold:FontWeights.Normal,TextTrimming=TextTrimming.CharacterEllipsis};
    }
    static TextBlock Glyph(string code,double size,string color){
        var t=Text(code,size,color);t.FontFamily=new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets");return t;
    }
    static StackPanel Stack(bool horizontal=false){
        return new StackPanel{Orientation=horizontal?Orientation.Horizontal:Orientation.Vertical};
    }
    static Border Box(Brush bg,double curve){
        return new Border{Background=bg,CornerRadius=new CornerRadius(curve)};
    }
    static T Pos<T>(T el,HorizontalAlignment h,VerticalAlignment v,double left=0,double top=0,double right=0,double bottom=0) where T:FrameworkElement{
        el.HorizontalAlignment=h; el.VerticalAlignment=v; el.Margin=new Thickness(left,top,right,bottom);return el;
    }
    static void Add(Grid g,UIElement el,int row=0,int col=0){Grid.SetRow(el,row); Grid.SetColumn(el,col);g.Children.Add(el);}
    static Button Btn(object content,string bg,Action click,string hint=null){
        var b=new Button{Template=ButtonSkin,Content=content,Background=B(bg),BorderThickness=new Thickness(1),
            BorderBrush=Brushes.Transparent,Cursor=Cursors.Hand,Padding=new Thickness(0),HorizontalContentAlignment=HorizontalAlignment.Stretch};
        if(hint!=null){b.ToolTip=hint;System.Windows.Automation.AutomationProperties.SetName(b,hint);}
        b.Click+=delegate{click();};return b;
    }
    static Button ActionButton(string title,string icon,string bg,string fg,Action run){
        var p=Stack(true);p.HorizontalAlignment=HorizontalAlignment.Center;
        if(icon!="")p.Children.Add(Glyph(icon,15,fg));
        if(title!=""){
            var label=Text(title,13,fg,true);
            if(icon!="")label.Margin=new Thickness(9,0,0,0);
            p.Children.Add(label);
        }
        var b=Btn(p,bg,run);b.Height=39;b.Padding=new Thickness(14,0,14,0);
        return b;
    }
    static Button IconButton(string glyph,string label,Action run,bool active=false){
        var icon=Glyph(glyph,17,active?"#FF8C9F":Light);
        icon.HorizontalAlignment=HorizontalAlignment.Center;
        var b=Btn(icon,"#AA0A1820",run,label);b.Width=b.Height=38;return b;
    }
    static void Row(Grid g,double value){
        g.RowDefinitions.Add(new RowDefinition{Height=value<0?new GridLength(1,GridUnitType.Star):new GridLength(value)});
    }
    BitmapSource Photo(Scene s,bool small){
        var file=s.id+(small?".small":"")+".jpg";
        var poster=Path.Combine(Root,"films",file);
        var key=category==Cinema&&File.Exists(poster)?poster:Path.Combine(Assets,file);
        if(small&&thumbs.ContainsKey(key))return thumbs[key];
        if(!small&&heroId==key)return heroImage;
        var b=new BitmapImage();
        b.BeginInit(); b.CacheOption=BitmapCacheOption.OnLoad;
        b.UriSource=new Uri(key);
        b.EndInit(); b.Freeze();
        if(small)thumbs.Add(key,b);
        else{heroId=key;heroImage=b;}
        return b;
    }
    static ImageBrush Fill(BitmapSource bitmap){
        var brush=new ImageBrush(bitmap){Stretch=Stretch.UniformToFill};brush.Freeze();return brush;
    }

    void LayoutShell(){
        root.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(223)});
        root.ColumnDefinitions.Add(new ColumnDefinition());
        var side=new Grid{Background=B("#111F27")};
        Add(root,side);Row(side,95);Row(side,-1);Row(side,193);
        var brand=Stack(true);
        brand.Children.Add(new Image{Source=Icon,Width=43,Height=43});
        var names=Stack();names.VerticalAlignment=VerticalAlignment.Center;names.Margin=new Thickness(12,0,0,0);
        names.Children.Add(Text("X-DevQueu",19,Light,true));
        names.Children.Add(Text("VISTAS  4K",10.5,Mint,true));brand.Children.Add(names);
        Add(side,Pos(brand,HorizontalAlignment.Left,VerticalAlignment.Center,23));
        navigation.Margin=new Thickness(14,0,14,0);
        Add(side,new ScrollViewer{Content=navigation,VerticalScrollBarVisibility=ScrollBarVisibility.Auto},1);
        actions.Margin=new Thickness(15,4,15,13);Add(side,actions,2);
        var main=new Grid{Margin=new Thickness(30,0,29,18)};
        Add(root,main,0,1); Row(main,86);Row(main,295);Row(main,70);Row(main,-1);
        main.SizeChanged+=delegate{
            main.RowDefinitions[1].Height=new GridLength(Math.Max(225,Math.Min(386,main.ActualHeight*.37)));
            int cols=main.ActualWidth>1150?5:main.ActualWidth<798?3:4;
            if(cards.Columns!=cols){cards.Columns=cols;Gallery();}
        };
        var top=new Grid(); Add(main,top);
        Add(top,Pos(Text("Thư viện",27,Light,true),HorizontalAlignment.Left,VerticalAlignment.Center));
        var right=Stack(true);
        Add(top,Pos(right,HorizontalAlignment.Right,VerticalAlignment.Center));
        var field=Box(B("#182932"),11); field.Width=242;field.Height=41;field.BorderBrush=B(Line);field.BorderThickness=new Thickness(1);
        var input=new Grid();field.Child=input;
        Add(input,Pos(Glyph("\uE721",15,Soft),HorizontalAlignment.Left,VerticalAlignment.Center,14));
        var hint=Text("Tìm ảnh, chủ đề…",13,Soft);
        Add(input,Pos(hint,HorizontalAlignment.Left,VerticalAlignment.Center,40));
        search.Background=Brushes.Transparent;search.BorderThickness=new Thickness(0);
        search.Padding=new Thickness(0);search.Foreground=B(Light);search.CaretBrush=B(Mint);
        search.SelectionBrush=B(Mint);search.FontSize=13;search.VerticalContentAlignment=VerticalAlignment.Center;
        search.Margin=new Thickness(38,0,12,0);search.ToolTip="Tìm cả khi gõ không dấu  ·  Ctrl+F";
        search.TextChanged+=delegate{hint.Visibility=search.Text==""?Visibility.Visible:Visibility.Hidden; Filter(true);};
        Add(input,search);right.Children.Add(field);right.Children.Add(toolbar);
        Add(main,hero,1);
        var bar=new Grid();
        var bucket=Stack(true);bucket.Children.Add(listTitle);count.Margin=new Thickness(11,3,0,0);bucket.Children.Add(count);
        Add(bar,Pos(bucket,HorizontalAlignment.Left,VerticalAlignment.Center));
        Add(bar,Pos(format,HorizontalAlignment.Right,VerticalAlignment.Center));
        Add(main,bar,2);
        list.Content=cards;list.VerticalScrollBarVisibility=ScrollBarVisibility.Auto;
        list.HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled;
        list.Margin=new Thickness(-6,-3,-14,0);
        list.PanningMode=PanningMode.VerticalOnly;
        root.Resources.Add(SystemParameters.VerticalScrollBarWidthKey,9.0);
        root.Resources.Add(typeof(ScrollBar),XamlReader.Parse(
            @"<Style xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' TargetType='ScrollBar'>
               <Setter Property='Width' Value='8'/><Setter Property='Template'><Setter.Value>
               <ControlTemplate TargetType='ScrollBar'>
                 <Track Name='PART_Track' Orientation='Vertical' IsDirectionReversed='True'>
                   <Track.Thumb><Thumb Cursor='Hand'><Thumb.Template><ControlTemplate TargetType='Thumb'>
                     <Border CornerRadius='3' Margin='2,5,0,5' Background='#40555F'/>
                   </ControlTemplate></Thumb.Template></Thumb></Track.Thumb>
                 </Track>
               </ControlTemplate>
               </Setter.Value></Setter>
            </Style>"));
        Add(main,list,3);
    }
    void Tools(){
        toolbar.Children.Clear();
        var schedule=ActionButton("Mỗi "+Period()+" phút","\uE823","#1B3439",Mint,delegate{});
        schedule.ToolTip="Chọn thứ tự phát và thời gian đổi ảnh";
        schedule.Margin=new Thickness(12,0,0,0);
        schedule.Click+=delegate{
            var menu=Stack();
            var frame=Box(B(Panel),14);frame.Padding=new Thickness(11);frame.Child=menu;
            frame.BorderBrush=B(Line);frame.BorderThickness=new Thickness(1);
            var fly=new Popup{PlacementTarget=schedule,Placement=PlacementMode.Bottom,Child=frame,StaysOpen=false,
                              AllowsTransparency=true,VerticalOffset=6};
            var heading=Text("Luân phiên "+visible.Count+" cảnh",13,Soft,true);
            heading.Margin=new Thickness(10,5,12,9);menu.Children.Add(heading);
            var shuffle=ActionButton(Shuffle?"Ngẫu nhiên  ✓":"Ngẫu nhiên","\uE8B1",Shuffle?"#213B3C":"Transparent",
                                     Shuffle?Mint:Light,delegate{fly.IsOpen=false;Apply(true,Period(),!Shuffle);});
            shuffle.IsEnabled=visible.Count>0;
            shuffle.ToolTip="Xem hết mỗi ảnh một lần trước khi trộn lại";
            menu.Children.Add(shuffle);
            var line=Box(B(Line),0);line.Height=1;line.Margin=new Thickness(7,7,7,6);menu.Children.Add(line);
            foreach(int n in new[]{1,3,5,10,15,30,60}){
                var b=ActionButton(n+" phút",Period()==n?"\uE73E":"",n==Period()?"#213B3C":"Transparent",
                                 n==Period()?Mint:Light,delegate{fly.IsOpen=false; Apply(true,n);});
                b.IsEnabled=visible.Count>0;
                menu.Children.Add(b);
            }
            fly.IsOpen=true;
        };
        toolbar.Children.Add(schedule);
    }
    void Heading(string name){
        var t=Text(name,10.7,Dim,true); t.Margin=new Thickness(13,15,0,9); navigation.Children.Add(t);
    }
    static FrameworkElement TopicIcon(string name,string glyph,string color){
        var shapes=new Dictionary<string,string>{
            {"Biển & đảo","M1,7 Q4,3 8,7 T15,7 T22,7 M1,13 Q4,9 8,13 T15,13 T22,13 M1,19 Q4,15 8,19 T15,19 T22,19"},
            {"Dưới biển","M1,7 L7,11 C12,3 19,7 23,12 C19,18 12,21 7,13 L1,17 Z M16,8 Q13,12 16,17 M19,11 L19,12"},
            {"Muông thú","M6,16 Q12,4 18,16 Q22,24 12,20 Q2,24 6,16Z M1,10 a2,3 0 1 1 4,0 a2,3 0 1 1 -4,0 M7,5 a2,3 0 1 1 4,0 a2,3 0 1 1 -4,0 M13,5 a2,3 0 1 1 4,0 a2,3 0 1 1 -4,0 M19,10 a2,3 0 1 1 4,0 a2,3 0 1 1 -4,0"},
            {"Núi & hồ","M1,19 L10,4 16,14 19,9 24,19 Z M7,10 L11,12 13,10"},
            {"Trời sao","M10,3 Q11,12 19,13 Q11,14 10,23 Q9,14 1,13 Q9,12 10,3Z M19,1 L19,7 M16,4 L22,4"}
        };
        if(!shapes.ContainsKey(name))return Glyph(glyph,16,color);
        return new System.Windows.Shapes.Path{Data=Geometry.Parse(shapes[name]),Stroke=B(color),StrokeThickness=1.25,
            StrokeLineJoin=PenLineJoin.Round,Stretch=Stretch.Uniform,Width=17,Height=17};
    }
    void Nav(string name,string icon,int amount){
        bool active=name==category;
        string fg=active?Mint:"#C7D4D9";
        var row=new Grid();
        Add(row,Pos(TopicIcon(name,icon,fg),HorizontalAlignment.Left,VerticalAlignment.Center,13));
        Add(row,Pos(Text(name,13.8,fg,active),HorizontalAlignment.Left,VerticalAlignment.Center,43));
        Add(row,Pos(Text(amount.ToString(),12,active?Mint:Dim),HorizontalAlignment.Right,VerticalAlignment.Center,0,0,14));
        var button=Btn(row,active?"#203E40":"Transparent",delegate{Choose(name);},name);
        button.Height=catalog.Count>48?28:41;button.Margin=new Thickness(0,0,0,2);
        if(!active){
            button.MouseEnter+=delegate{button.Background=B("#1B303A");};
            button.MouseLeave+=delegate{button.Background=Brushes.Transparent;};
        }
        navigation.Children.Add(button);
    }
    void Sidebar(){
        navigation.Children.Clear(); actions.Children.Clear();
        Heading("BỘ SƯU TẬP");
        Nav(All,"\uECA5",catalog.Count);Nav(Star,"\uEB51",fav.Count);
        if(!Still&&films.Count>0)Nav(Cinema,"\uE714",films.Count);
        Heading("KHÁM PHÁ");
        var icons=new Dictionary<string,string>{
            {"Núi & hồ","\uE91B"},{"Rừng & hoa","\uE8BE"},{"Biển & đảo","\uE81E"},
            {"Dưới biển","\uE90C"},{"Muông thú","\uE8FA"},{"Trời sao","\uE708"},
            {"Thành phố","\uEC06"},{"Kiến trúc","\uE80F"},{"Nội thất","\uE7F4"},
            {"Tốc độ","\uE804"},{"Du lịch","\uE909"},{"Sắc màu","\uE790"},
            {"Thú cưng","\uE8FA"},{"Chim trời","\uE709"},{"Hoa & lá","\uE8BE"},
            {"Cận cảnh","\uE71E"},{"Phiêu lưu","\uE81D"},{"Vũ trụ","\uE7C1"},
            {"Trà & cà phê","\uEC32"},{"Âm nhạc","\uE8D6"},{"Ẩm thực","\uED56"},
            {"Sách & ảnh","\uE82D"},{"Công nghệ","\uE770"},{"Thể thao","\uE805"}
        };
        foreach(var group in catalog.GroupBy(x=>x.group)){
            string icon;
            if(!icons.TryGetValue(group.Key,out icon))icon="\uE91B";
            Nav(group.Key,icon,group.Count());
        }
        var line=Box(B(Line),0);line.Height=1;line.Margin=new Thickness(7,0,7,12);actions.Children.Add(line);
        var on=Text("ĐANG HIỂN THỊ",10.5,Dim,true);on.Margin=new Thickness(10,0,0,5);actions.Children.Add(on);
        status.Margin=new Thickness(10,0,0,10);actions.Children.Add(status);
        Layer("Desktop","natureDesktop","desktopStill","\uE7F4");
        Layer("Taskbar","nature","natureStill","\uE737");
        if(Still){
            string order=Get("natureOrder","");
            bool playing=Shuffle&&Get("natureScene","")=="cinema"&&order.Length>0;
            var mode=Text(playing?"Ngẫu nhiên   ·   "+(Get("natureOffset",0)+1)+" / "+order.Split(',').Length:
                          "Ảnh tĩnh   ·   3840 × 2400",12,playing?Mint:Soft,true);
            if(playing)mode.ToolTip="Mỗi ảnh xuất hiện một lần trong một vòng";
            mode.Margin=new Thickness(10,12,0,0);actions.Children.Add(mode);return;
        }
        int fps=Get("natureFps",16);
        var speed=ActionButton("Chuyển động  ·  "+fps+" fps","\uE9D9","#172C35",Soft,
            delegate{Save(delegate{cfg["natureFps"]=fps<16?16:fps<24?24:8;});});
        speed.Height=34; speed.ToolTip="Đổi giữa 8, 16 và 24 khung hình mỗi giây";speed.Margin=new Thickness(0,4,0,0);
        actions.Children.Add(speed);
    }
    void Layer(string title,string key,string still,string icon){
        bool enabled=Get(key,false), frozen=Get(still,false);
        var row=new Grid();
        Add(row,Pos(Glyph(icon,14,Soft),HorizontalAlignment.Left,VerticalAlignment.Center,9));
        Add(row,Pos(Text(title,13,Light),HorizontalAlignment.Left,VerticalAlignment.Center,33));
        Add(row,Pos(Text(!enabled?"Tắt":frozen?"Tĩnh":"Động",12,enabled?Mint:Dim,true),
            HorizontalAlignment.Right,VerticalAlignment.Center,0,0,12));
        var b=Btn(row,"Transparent",delegate{
            Save(delegate{cfg[key]=!enabled||!frozen;cfg[still]=enabled&&!frozen;});
        },"Chuyển giữa nền động, nền tĩnh và tắt");
        b.Height=35;actions.Children.Add(b);
    }
    void Hero(){
        hero.Children.Clear();
        if(visible.Count==0){
            var empty=Box(B(Panel),19);
            var body=Stack();body.VerticalAlignment=VerticalAlignment.Center;body.HorizontalAlignment=HorizontalAlignment.Center;
            body.Children.Add(Text(category==Star && search.Text==""?"Nhấn trái tim để lưu cảnh bạn thích":"Không tìm thấy cảnh phù hợp",19,Light,true));
            var back=ActionButton("Xem tất cả","\uE72B","#253F43",Mint,delegate{Choose(All);});
            back.Margin=new Thickness(0,19,0,0);back.HorizontalAlignment=HorizontalAlignment.Center;
            body.Children.Add(back);empty.Child=body;Add(hero,empty);return;
        }
        var art=new ImageBrush(Photo(selected,false)){Stretch=Stretch.UniformToFill};
        if(new[]{"moraine","milkyway","summit","lagoon","dusk","polar","camp","valley","lavender"}.Contains(selected.id))
            art.Viewbox=new Rect(0,0,1,.64);
        var image=Box(art,19);
        RenderOptions.SetBitmapScalingMode(image,BitmapScalingMode.HighQuality);
        Add(hero,image);
        Add(hero,Box(Fade("#9305141B","#0005151B",0),19));
        Add(hero,Box(Fade("#000A1822","#BC09141D",90),19));
        var meta=Stack(true);
        var tag=Box(B("#95102029"),8);tag.Padding=new Thickness(12,6,12,6);
        bool hasFilm=!Still&&films.Contains(selected.id);
        bool still=Still||selected.photoOnly;
        tag.Child=Text((still?"ẢNH 4K":hasFilm?"▶   PHIM 4K":"4K")+"    /    "+selected.group.ToUpperInvariant(),11.4,hasFilm?Mint:Light,true);
        if(!String.IsNullOrEmpty(selected.source))
            tag.ToolTip=(String.IsNullOrEmpty(selected.credit)?"":selected.credit+"\nCC BY 4.0  ·  Cắt khung 16∶10\n")+selected.source;
        meta.Children.Add(tag);
        if(selected.id==current && (Get("nature",true)||Get("natureDesktop",false))){
            var active=Box(B("#CF133C38"),8);active.Padding=new Thickness(11,6,11,6);
            active.Child=Text("●   Đang dùng",11.4,Mint,true);
            active.Margin=new Thickness(8,0,0,0);meta.Children.Add(active);
        }
        Add(hero,Pos(meta,HorizontalAlignment.Left,VerticalAlignment.Top,27,22));
        bool liked=fav.Contains(selected.id);
        var heart=IconButton(liked?"\uEB52":"\uEB51",liked?"Bỏ yêu thích":"Thêm vào yêu thích",delegate{Favorite(selected);},liked);
        Add(hero,Pos(heart,HorizontalAlignment.Right,VerticalAlignment.Top,0,20,22));
        var bodyPane=Stack();
        var title=Text(selected.title,37,"White",true);bodyPane.Children.Add(title);
        var caption=category==Cinema?"Cảnh quay thật  •  Phát ngoại tuyến  •  Chế độ tĩnh giữ ảnh gốc":selected.detail;
        var desc=Text(caption,14,"#E1EBF1");desc.Margin=new Thickness(1,5,0,0);
        bodyPane.Children.Add(desc);
        var buttons=Stack(true);buttons.Margin=new Thickness(0,21,0,0);
        var apply=ActionButton("Ghim cảnh","\uE718",Mint,"#08251F",delegate{Apply(false,Period());});
        apply.ToolTip="Giữ cảnh này cho đến khi bạn bật lại luân phiên";
        buttons.Children.Add(apply);
        var play=ActionButton(still?"Xem ảnh":hasFilm?"Xem phim":"Xem động",still?"\uE740":"\uE768",
                              "#B9263944",Light,delegate{if(still)PreviewPhoto();else PreviewScene();});
        if(still)play.ToolTip="Toàn màn hình   ·   ←  →  chuyển ảnh   ·   Esc để đóng";
        play.Margin=new Thickness(9,0,0,0);buttons.Children.Add(play);
        var rotate=ActionButton((Shuffle?"Trộn ảnh":"Luân phiên")+"  ·  "+visible.Count,Shuffle?"\uE8B1":"\uE8EE","#B9263944",Light,delegate{Apply(true,Period());});
        rotate.ToolTip=Shuffle?"Trộn nhóm ảnh đang lọc. Giữ tiến độ khi nhóm ảnh không đổi.":
                               "Chạy lần lượt các cảnh đang lọc, bắt đầu từ cảnh này";
        rotate.Margin=new Thickness(9,0,0,0);buttons.Children.Add(rotate);
        bodyPane.Children.Add(buttons);
        Add(hero,Pos(bodyPane,HorizontalAlignment.Stretch,VerticalAlignment.Bottom,27,0,120,25));
        var arrows=Stack(true);
        arrows.Children.Add(IconButton("\uE76B","Cảnh trước",delegate{Step(-1);}));
        var next=IconButton("\uE76C","Cảnh sau",delegate{Step(1);});
        next.Margin=new Thickness(6,0,0,0);arrows.Children.Add(next);
        Add(hero,Pos(arrows,HorizontalAlignment.Right,VerticalAlignment.Bottom,0,0,22,25));
    }
    void Gallery(){
        if(visible==null)return;
        cards.Children.Clear();
        listTitle.Text=search.Text!=""?"Kết quả tìm kiếm":category==All?(Still?"Tất cả ảnh":"Tất cả phong cảnh"):category;
        count.Text=visible.Count+(Still?" ảnh":" cảnh");
        format.Text=category==Cinema?"3840 × 2160   ·   16∶9":"3840 × 2400   ·   16∶10";
        foreach(var s in visible){
            var card=new Grid{Height=137};
            var photo=Box(Fill(Photo(s,true)),12);
            RenderOptions.SetBitmapScalingMode(photo,BitmapScalingMode.HighQuality);
            Add(card,photo);
            var shade=Fade("#0009141C","#EE08141C",90);
            shade.GradientStops.Add(new GradientStop(Color.FromArgb(6,7,19,26),.41));
            Add(card,Box(shade,12));
            Add(card,Pos(Text(s.title,14,"White",true),HorizontalAlignment.Stretch,VerticalAlignment.Bottom,14,0,9,14));
            if(fav.Contains(s.id))Add(card,Pos(Glyph("\uEB52",15,"#FF91AC"),HorizontalAlignment.Right,VerticalAlignment.Top,0,12,12));
            if(!Still&&films.Contains(s.id)&&s.id!=current){
                var mark=Box(B("#C30A191F"),7);mark.Padding=new Thickness(8,4,8,4);
                mark.Child=Text("▶  4K",10,Mint,true);
                Add(card,Pos(mark,HorizontalAlignment.Left,VerticalAlignment.Top,10,10));
            }
            if(s.id==current){
                var badge=Box(B("#CE102F2E"),8);badge.Padding=new Thickness(8,4,8,4);
                badge.Child=Text("●  Đang dùng",10,Mint,true);
                Add(card,Pos(badge,HorizontalAlignment.Left,VerticalAlignment.Top,10,10));
            }
            var edge=Box(Brushes.Transparent,12);edge.BorderBrush=s==selected?B(Mint):Brushes.Transparent;edge.BorderThickness=new Thickness(2);
            Add(card,edge);
            var btn=Btn(card,"Transparent",delegate{Select(s);},s.title+"  ·  "+s.group);
            btn.Margin=new Thickness(5,5,5,6);
            btn.MouseEnter+=delegate{edge.BorderBrush=B(s==selected?Mint:"#CCFFFFFF");};
            btn.MouseLeave+=delegate{edge.BorderBrush=s==selected?B(Mint):Brushes.Transparent;};
            cards.Children.Add(btn);
        }
    }

    static string Python(){return File.ReadAllText(Path.Combine(Root,"pythonw.txt")).Trim();}
    static void EnsureWidget(){
        Mutex found;
        if(Mutex.TryOpenExisting(@"Local\DevqWidget",out found)){found.Dispose();return;}
        Process.Start(new ProcessStartInfo(Python(),"\""+Path.Combine(Root,"taskbar_widget.py")+"\""){
            UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=Root});
    }
    void PreviewPhoto(){
        var choices=visible.ToList();
        int index=choices.IndexOf(selected);
        var image=new Image{Source=Photo(selected,false),Stretch=Stretch.Uniform};
        RenderOptions.SetBitmapScalingMode(image,BitmapScalingMode.HighQuality);
        var popup=new Window{Owner=this,WindowStyle=WindowStyle.None,ResizeMode=ResizeMode.NoResize,
            WindowState=WindowState.Maximized,Background=Brushes.Black,Content=image,ShowInTaskbar=false};
        popup.KeyDown+=(o,e)=>{
            if(e.Key==Key.Escape){popup.Close();return;}
            if(e.Key!=Key.Left&&e.Key!=Key.Right)return;
            index=(index+choices.Count+(e.Key==Key.Right?1:-1))%choices.Count;
            image.Source=Photo(choices[index],false);
        };
        popup.MouseLeftButtonDown+=(o,e)=>popup.Close();
        popup.ShowDialog();
        if(visible.Contains(choices[index]))Select(choices[index]);
    }
    void PreviewScene(){
        var panel=new Grid{Background=Brushes.Black};
        var popup=new Window{Owner=this,WindowStartupLocation=WindowStartupLocation.CenterOwner,
            Background=Brushes.Black,Width=Math.Min(SystemParameters.WorkArea.Width,1290),
            Height=Math.Min(SystemParameters.WorkArea.Height,840),Content=panel,Title=selected.title+"   •   Xem động"};
        var image=new Image{Source=Photo(selected,false),Stretch=Stretch.Uniform};
        RenderOptions.SetBitmapScalingMode(image,BitmapScalingMode.HighQuality);Add(panel,image);
        var info=Box(B("#CC08141D"),9);info.Padding=new Thickness(13,8,13,8);
        var text=Text("Đang dựng cảnh…",13,Light,true);info.Child=text;
        Add(panel,Pos(info,HorizontalAlignment.Left,VerticalAlignment.Bottom,20,0,0,20));
        popup.KeyDown+=(o,e)=>{if(e.Key==Key.Escape)popup.Close();};
        const int w=3840,h=2400;
        var bitmap=new WriteableBitmap(w,h,96,96,PixelFormats.Bgra32,null);
        var stopped=new CancellationTokenSource();
        var proc=new Process{StartInfo=new ProcessStartInfo(Path.Combine(Path.GetDirectoryName(Python()),"python.exe"),
            "\""+Path.Combine(Root,"widget_vistas.py")+"\" "+selected.id){
            UseShellExecute=false,RedirectStandardOutput=true,CreateNoWindow=true,WorkingDirectory=Root}};
        try{proc.Start();}catch(Exception error){MessageBox.Show(this,error.Message);return;}
        var stream=proc.StandardOutput.BaseStream;
        var work=new Thread(delegate(){
            var frame=new byte[w*h*4];
            try{
                while(!stopped.IsCancellationRequested){
                    int used=0;
                    while(used<frame.Length){
                        int read=stream.Read(frame,used,frame.Length-used);
                        if(read==0)throw new EndOfStreamException();
                        used+=read;
                    }
                    Dispatcher.Invoke(new Action(delegate{
                        if(stopped.IsCancellationRequested)return;
                        bitmap.WritePixels(new Int32Rect(0,0,w,h),frame,w*4,0);
                        image.Source=bitmap;info.Visibility=Visibility.Collapsed;
                    }));
                }
            }catch(Exception){
                if(!stopped.IsCancellationRequested) Dispatcher.BeginInvoke(new Action(delegate{
                    text.Text="Ảnh tĩnh  ·  Không mở được bản xem động OpenGL";info.Visibility=Visibility.Visible;
                }));
            }finally{stream.Dispose();proc.Dispose();}
        });
        work.IsBackground=true;work.Start();
        popup.Closed+=delegate{stopped.Cancel();};
        popup.ShowDialog();
    }
    static void Shortcut(bool add){
        string link=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs),"X-DevQueu - Vistas 4K.lnk");
        if(!add){File.Delete(link);return;}
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic item=shell.CreateShortcut(link);
        item.TargetPath=Path.Combine(Root,"X-DevQueu.exe");
        item.Description="Thư viện phong cảnh 4K cho desktop và taskbar";
        item.WorkingDirectory=Root;
        item.IconLocation=Path.Combine(Root,"Vistas.ico");
        item.Save();
    }
    void Export(string file,int scale){
        var size=new Size(1220,808);
        root.Measure(size);root.Arrange(new Rect(size));root.UpdateLayout();
        var target=new RenderTargetBitmap((int)size.Width*scale,(int)size.Height*scale,96*scale,96*scale,PixelFormats.Pbgra32);
        target.Render(root);
        var encoder=new PngBitmapEncoder(); encoder.Frames.Add(BitmapFrame.Create(target));
        using(var output=File.Create(file))encoder.Save(output);
    }
    void Verify(){
        if(catalog.Count<48 || visible.Count!=catalog.Count || catalog.Select(x=>x.id).Distinct().Count()!=catalog.Count)throw new Exception("Danh mục");
        foreach(var s in catalog){
            if(Photo(s,false).PixelWidth!=3840 || Photo(s,false).PixelHeight!=2400)throw new Exception(s.id);
        }
        if(films.Count>0){
            Choose(Cinema);
            if(visible.Count!=films.Count || visible.Any(s=>!films.Contains(s.id)))throw new Exception("Phim");
            Apply(true,5);
            if(Playing()!=selected.id)throw new Exception("Danh sách phim");
            Choose(All);
        }
        Save(delegate{cfg["desktopStill"]=true;cfg["natureStill"]=true;});
        foreach(string name in catalog.Select(x=>x.group).Distinct()){
            Choose(name);
            if(!visible.Any()||visible.Any(x=>x.group!=name))throw new Exception(name);
        }
        Choose(All);
        search.Text="rua";
        if(!visible.Any(x=>x.id=="turtle"))throw new Exception("Tìm kiếm");
        Select(catalog.First(x=>x.id=="turtle"));Favorite(selected); Choose(Star);
        if(visible.Count!=1)throw new Exception("Yêu thích");
        Apply(false,5);
        if(Playing()!="turtle")throw new Exception("Ghim");
        Choose("Dưới biển"); Step(1); Apply(true,15);
        if(Get("naturePlaylist","").Split(',').Length!=visible.Count||Playing()!=selected.id||Period()!=15)throw new Exception("Chủ đề");
        Save(delegate{cfg["natureEpoch"]=(int)Now()-900;});
        if(Playing()==selected.id)throw new Exception("Đổi cảnh");
        Apply(true,3,true);
        string order=String.Join(",",visible.Select(x=>x.id).Reverse());
        Save(delegate{cfg["natureOrder"]=order;cfg["natureOffset"]=1;cfg["natureEpoch"]=(int)Now()-1800;});
        if(Playing()!=order.Split(',')[1]||Period()!=3)throw new Exception("Trộn ảnh");
        Apply(true,10);Read();
        if(Playing()!=order.Split(',')[1]||Get("natureOrder","")!=order)throw new Exception("Giữ vòng");
        Choose(All);Apply(true,5,false);Read();
        if(Get("naturePlaylist","?")!=""||Period()!=5||!Get("autoPower",false)||Get("keep",0)!=742)throw new Exception("Cấu hình");
    }
    [STAThread] public static int Main(string[] args){
        bool test=args.Length>0;
        try{
            if(test && args[0]=="--link"){Shortcut(true);return 0;}
            if(test && args[0]=="--unlink"){Shortcut(false);return 0;}
            var app=new Application();
            if(test){
                var file=Path.GetTempFileName();
                try{
                    File.WriteAllText(file,@"{""natureScene"":""cinema"",""natureEpoch"":"+Now()+
                        @",""natureDesktop"":true,""nature"":true,""natureFps"":16,""autoPower"":true,""keep"":742}",Utf8);
                    var window=new Vistas(file,true);
                    if(args[0]=="--verify")window.Verify();
                    else if(args[0]=="--preview"||args[0]=="--stills"){
                        if(args[0]=="--stills")window.Save(delegate{
                            window.cfg["desktopStill"]=true;window.cfg["natureStill"]=true;
                            window.cfg["natureShuffle"]=true;window.cfg["natureMinutes"]=3;
                            window.cfg["natureOrder"]=String.Join(",",window.catalog.Select(x=>x.id));
                        });
                        if(args.Length>=4)window.Choose(args[3]);
                        window.Export(args[1],args.Length>=3?int.Parse(args[2]):1);
                    }
                    return 0;
                }finally{File.Delete(file);}
            }
            EnsureWidget();
            return app.Run(new Vistas(Path.Combine(Root,"config.json"),false));
        }catch(Exception err){
            if(test)File.WriteAllText(Path.Combine(Root,"Vistas.error.log"),err.ToString(),Utf8);
            else MessageBox.Show(err.Message,"X-DevQueu",MessageBoxButton.OK,MessageBoxImage.Warning);
            return 1;
        }
    }
}
