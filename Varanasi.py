import streamlit as st
import pandas as pd
from datetime import datetime
import calendar
import altair as alt
import re
import io

# --- MUST BE THE FIRST STREAMLIT COMMAND ---
st.set_page_config(page_title="Varanasi DSP Dashboard", layout="wide", initial_sidebar_state="collapsed")

# ==========================================
# 1. VARANASI EXCEL COLUMN HEADERS & URLS
# ==========================================
COL_TICKET_ID   = "Issue Number"
COL_SUBCATEGORY = "Subcategory"
COL_STATUS      = "Status Name"
COL_CREATED     = "Created At"
COL_RESOLVED    = "Resolved At"
COL_ZONE        = "Zone Name"
COL_WARD        = "Ward Name"
COL_BEFORE_IMG  = "Before Photo Link"
COL_AFTER_IMG   = "After Photo Link"
COL_SURVEYOR    = "User Name"
COL_ASSIGNED    = "Assigned User Name"

# --- Google Sheet URLs (Converted for CSV Export) ---
CIVIL_SHEET_URL = "https://docs.google.com/spreadsheets/d/1dOyRkD3Dze_357E_DJTGhynnpkPa6bw3BLXcXhRZWAQ/export?format=csv&gid=0"
SANITATION_SHEET_URL = "https://docs.google.com/spreadsheets/d/1R7NnhOQNibQtAI6OnUjvg8BtZ-SZGRKcIHi0f_qRM68/export?format=csv&gid=1074591996"
SUBCATEGORY_SHEET_URL = "https://docs.google.com/spreadsheets/d/1dOyRkD3Dze_357E_DJTGhynnpkPa6bw3BLXcXhRZWAQ/export?format=csv&gid=2005007155"
SURVEYOR_LIST_SHEET_URL = "https://docs.google.com/spreadsheets/d/1dOyRkD3Dze_357E_DJTGhynnpkPa6bw3BLXcXhRZWAQ/export?format=csv&gid=1801847585"
EXTERNAL_AGENCY_URL = "https://docs.google.com/spreadsheets/d/1dOyRkD3Dze_357E_DJTGhynnpkPa6bw3BLXcXhRZWAQ/export?format=csv&gid=1615906696"

# ==========================================
# 2. STATUS CONFIGURATION & CLEANING
# ==========================================
STATUS_COLUMNS = ["PENDING", "CLOSED"]
UNRESOLVED_STATUSES = ["PENDING"]

VARANASI_CLOSED_FLAGS = ["Resolved", "Closed / Complied"]

def clean_text(text):
    s = str(text).lower()
    s = " ".join(s.split())
    s = re.sub(r'[^a-z0-9]+$', '', s)
    return s

def location_clean(text):
    """Aggressively strips parenthesis, 'zone', 'ward', 'no', and leading zeros for fuzzy matching."""
    s = str(text).lower()
    s = re.sub(r'\(.*?\)', '', s)
    s = re.sub(r'\b(zone|ward|no|number)\b', '', s)
    s = re.sub(r'[^a-z0-9]', '', s)
    if s.isdigit():
        s = str(int(s)) # Converts "01" to "1"
    return s

# ==========================================
# HELPER FUNCTIONS
# ==========================================

@st.cache_data(ttl=600)
def load_mappings():
    # 1. Subcategory Mapping
    try:
        sub_df = pd.read_csv(SUBCATEGORY_SHEET_URL)
        sub_df.columns = sub_df.columns.str.strip() 
        if "Category" in sub_df.columns and "Subcategory in Data Dump" in sub_df.columns:
            subcat_mapping = {clean_text(row["Subcategory in Data Dump"]): str(row["Category"]).strip().title() for _, row in sub_df.iterrows() if pd.notna(row["Category"])}
        else: subcat_mapping = {}
    except Exception: subcat_mapping = {}

    # 2. Surveyor Mapping
    try:
        surv_df = pd.read_csv(SURVEYOR_LIST_SHEET_URL)
        surv_mapping = {clean_text(row[surv_df.columns[0]]): str(row[surv_df.columns[1]]).strip() for _, row in surv_df.iterrows() if str(row[surv_df.columns[1]]).lower() != 'nan'}
    except: surv_mapping = {}

    # --- FUZZY HIERARCHY MAPPER ---
    def extract_hierarchy(sheet_df, l1_search_term):
        hierarchy_list = []
        if sheet_df.empty: return hierarchy_list
        
        zone_col = next((c for c in sheet_df.columns if 'zone' in str(c).lower()), None)
        ward_col = next((c for c in sheet_df.columns if 'ward' in str(c).lower()), None)
        sup_col = next((c for c in sheet_df.columns if 'supervisor' in str(c).lower()), None)
        l1_col = next((c for c in sheet_df.columns if l1_search_term.lower() in str(c).lower()), None)
        
        if zone_col and ward_col and sup_col and l1_col:
            for _, row in sheet_df.iterrows():
                z_val, w_val = row[zone_col], row[ward_col]
                
                if pd.isna(z_val) or pd.isna(w_val) or str(z_val).lower() == 'nan' or str(w_val).lower() == 'nan': 
                    continue
                
                z = location_clean(z_val)
                w = location_clean(w_val)
                
                sup_name = str(row[sup_col]).strip()
                l1_name = str(row[l1_col]).strip()
                
                if sup_name.lower() == 'nan' or not sup_name: sup_name = 'Unassigned'
                if l1_name.lower() == 'nan' or not l1_name: l1_name = 'Unassigned'
                    
                # We store this as a list of dictionaries so we can perform fuzzy matching later
                hierarchy_list.append({
                    'zone': z,
                    'ward': w,
                    'sup': sup_name,
                    'l1': l1_name
                })
                    
        return hierarchy_list

    # 3. Civil / Engineering Hierarchy
    try:
        civ_df = pd.read_csv(CIVIL_SHEET_URL)
        civ_hierarchy = extract_hierarchy(civ_df, "JE")
    except: civ_hierarchy = []

    # 4. Sanitation Hierarchy
    try:
        san_df = pd.read_csv(SANITATION_SHEET_URL)
        san_hierarchy = extract_hierarchy(san_df, "SFI")
    except: san_hierarchy = []

    # 5. External Agencies
    try:
        ext_df = pd.read_csv(EXTERNAL_AGENCY_URL)
        ext_df.columns = ext_df.columns.str.strip()
    except: ext_df = pd.DataFrame()

    return subcat_mapping, surv_mapping, civ_hierarchy, san_hierarchy, ext_df

def display_with_fixed_footer(df, show_closure=True):
    if df.empty:
        st.warning("⚠️ No data available to display.")
        return
    body = df.iloc[:-1]
    total = df.iloc[[-1]]
    
    config = {}
    if show_closure and '% Closure' in df.columns: config['% Closure'] = st.column_config.NumberColumn(format="%.2f%%")
    if 'Avg Closure Time (Days)' in df.columns: config['Avg Closure Time (Days)'] = st.column_config.NumberColumn(format="%.1f")
        
    st.dataframe(body, use_container_width=True, column_config=config)
    st.markdown("⬇️ **Grand Total**") 
    st.dataframe(total, use_container_width=True, column_config=config)

@st.cache_data
def process_data(df):
    df.columns = df.columns.str.strip()
    
    missing_cols = [col for col in [COL_SUBCATEGORY, COL_STATUS, COL_CREATED] if col not in df.columns]
    if missing_cols:
        st.error(f"❌ Missing critical columns in data: {', '.join(missing_cols)}")
        st.stop()
        
    if COL_WARD in df.columns:
        df[COL_WARD] = df[COL_WARD].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        
    subcat_mapping, surv_mapping, civ_hierarchy, san_hierarchy, ext_df = load_mappings()
    
    df['Subcategory_Clean'] = df[COL_SUBCATEGORY].apply(clean_text)
    df['MainCategory'] = df['Subcategory_Clean'].map(subcat_mapping).fillna("Unmapped Category")
    df['Subcategory_Clean'] = df[COL_SUBCATEGORY].astype(str).str.strip().str.title()
    
    if COL_SURVEYOR in df.columns and surv_mapping:
        df['Surv_Clean'] = df[COL_SURVEYOR].apply(clean_text)
        df['Rationalised_Surveyor'] = df['Surv_Clean'].map(surv_mapping).fillna(df[COL_SURVEYOR])
        df[COL_SURVEYOR] = df['Rationalised_Surveyor']
    else:
        df[COL_SURVEYOR] = df[COL_SURVEYOR].astype(str).str.strip()

    # --- FUZZY HIERARCHY ASSIGNMENT LOGIC ---
    def assign_hierarchy(row):
        cat = str(row['MainCategory']).lower()
        dump_z = location_clean(row.get(COL_ZONE, ''))
        dump_w = location_clean(row.get(COL_WARD, ''))
        
        h_list = san_hierarchy if 'sanitation' in cat else civ_hierarchy
        
        for mapping in h_list:
            sheet_z = mapping['zone']
            sheet_w = mapping['ward']
            
            # 1. Zone must match exactly (e.g., "1" == "1")
            if dump_z == sheet_z:
                # 2. Fuzzy Ward Match: If the Ward in the sheet is INSIDE the Ward in the dump, it's a match!
                if sheet_w != '' and dump_w != '' and (sheet_w in dump_w or dump_w in sheet_w):
                    return pd.Series([mapping['sup'], mapping['l1']])
                    
        return pd.Series(['Unassigned Supervisor', 'Unassigned L1'])
            
    df[['Reporting_Supervisor', 'Reporting_L1']] = df.apply(assign_hierarchy, axis=1)
    df['Reporting Officer'] = df['Reporting_Supervisor']
    
    if COL_ASSIGNED in df.columns: df[COL_ASSIGNED] = df[COL_ASSIGNED].astype(str).str.strip()
    else: df[COL_ASSIGNED] = 'Unassigned'
    
    def get_bucket(status_name):
        s = str(status_name).strip().lower()
        if s in [x.lower() for x in VARANASI_CLOSED_FLAGS]: return "CLOSED"
        else: return "PENDING"
            
    df['StatusBucket'] = df[COL_STATUS].apply(get_bucket)
    
    # --- DATE FIX: FORCING DD/MM/YYYY FORMAT ---
    df[COL_CREATED] = pd.to_datetime(df[COL_CREATED], errors='coerce', dayfirst=True)
    
    if COL_RESOLVED in df.columns:
        df[COL_RESOLVED] = pd.to_datetime(df[COL_RESOLVED], errors='coerce', dayfirst=True)
        df['ClosureTimeDays'] = (df[COL_RESOLVED] - df[COL_CREATED]).dt.days
        df['ClosureTimeDays'] = df['ClosureTimeDays'].apply(lambda x: x if pd.notna(x) and x >= 0 else None)
    else:
        df['ClosureTimeDays'] = None
        
    now = datetime.now()
    df['AgeDays'] = (now - df[COL_CREATED]).dt.days
    
    def get_age_bucket(row):
        if row['StatusBucket'] == 'CLOSED': return "Closed"
        days = row['AgeDays']
        if pd.isna(days): return "Unknown"
        if days < 30: return "< 1 Month"
        elif 30 <= days <= 180: return "1-6 Months"
        elif 180 < days <= 365: return "6-12 Months"
        else: return "> 1 Year"
    df['AgeBucket'] = df.apply(get_age_bucket, axis=1)
    
    return df, ext_df, civ_hierarchy, san_hierarchy

# --- UPDATED PIVOT SUMMARY TO DISPLAY RAW STATUSES ---
def generate_pivot_summary(df, group_col, label_suffix="Total", show_avg_time=False):
    if df.empty: return pd.DataFrame()
    
    # Pivot using the raw statuses directly from the dump
    summary = df.groupby([group_col, COL_STATUS]).size().unstack(fill_value=0)
    raw_statuses = list(summary.columns)
    
    # Determine which columns are "Closed" vs "Pending"
    closed_cols = [c for c in raw_statuses if str(c).strip().lower() in [x.lower() for x in VARANASI_CLOSED_FLAGS]]
    pending_cols = [c for c in raw_statuses if c not in closed_cols]
    
    # Standardize to only output a 'Pending' column (removing Total Unresolved)
    summary['Pending'] = summary[pending_cols].sum(axis=1) if pending_cols else 0
    summary['Grand Total'] = summary[raw_statuses].sum(axis=1)
    summary['% Closure'] = ((summary[closed_cols].sum(axis=1) if closed_cols else 0) / summary['Grand Total'] * 100).fillna(0).round(2)
    
    if show_avg_time and 'ClosureTimeDays' in df.columns:
        summary['Avg Closure Time (Days)'] = df.groupby(group_col)['ClosureTimeDays'].mean().round(1)

    total_row_data = {col: summary[col].sum() for col in raw_statuses + ['Pending', 'Grand Total']}
    total_closed = sum(total_row_data[c] for c in closed_cols)
    total_row_data['% Closure'] = round((total_closed / total_row_data['Grand Total'] * 100), 2) if total_row_data['Grand Total'] > 0 else 0
    
    if show_avg_time and 'ClosureTimeDays' in df.columns:
        total_row_data['Avg Closure Time (Days)'] = df['ClosureTimeDays'].mean().round(1)
    
    total_row = pd.DataFrame([total_row_data], index=[f'**{label_suffix}**'])
    
    cols_order = raw_statuses + ['Pending', 'Grand Total', '% Closure']
    if show_avg_time and 'ClosureTimeDays' in df.columns: cols_order.append('Avg Closure Time (Days)')
    
    summary = summary.sort_values(by='Pending', ascending=False)
    return pd.concat([summary, total_row])[cols_order]

def generate_aging_summary(df, group_col):
    if 'AgeBucket' not in df.columns or df.empty: return pd.DataFrame()
    summary = df.groupby([group_col, 'AgeBucket']).size().unstack(fill_value=0)
    cols = ['< 1 Month', '1-6 Months', '6-12 Months', '> 1 Year']
    for c in cols:
        if c not in summary.columns: summary[c] = 0
    summary = summary[cols]
    # Standardize phrasing to "Pending"
    summary['Total Pending'] = summary.sum(axis=1)
    return summary.sort_values('Total Pending', ascending=False)

# ==========================================
# MAIN APP
# ==========================================

def main():
    st.title("🕉️ Varanasi DSP Dashboard")
    st.markdown("---")
    
    st.sidebar.header("📂 Data Source")
    uploaded_file = st.sidebar.file_uploader("Upload Varanasi Data Dump", type=['xlsx', 'csv', 'xls'])

    st.sidebar.markdown("---")
    st.sidebar.header("🧭 Navigation")
    
    if 'current_view' not in st.session_state: st.session_state.current_view = "Main Category Summary"
    
    views = [
        "Main Category Summary", "Subcategory Drill-Down", "Zone-wise Drill-Down", 
        "External Agencies (NEW)", "Officer Leaderboard", "Age-wise Pendency", 
        "Monthly Trend Analysis", "Custom Date Range Analysis", 
        "Quarterly Performance (FY)", "Surveyor Performance"
    ]
    
    for view in views:
        btn_type = "primary" if st.session_state.current_view == view else "secondary"
        if st.sidebar.button(view, use_container_width=True, type=btn_type):
            st.session_state.current_view = view
            st.rerun()

    if uploaded_file is not None:
        try:
            with st.spinner("Processing Varanasi Engine..."):
                file_name = uploaded_file.name.lower()
                if file_name.endswith('.csv'): df_raw = pd.read_csv(uploaded_file, encoding='utf-8')
                elif file_name.endswith('.xlsx'): df_raw = pd.read_excel(uploaded_file, engine='openpyxl')
                elif file_name.endswith('.xls'): df_raw = pd.read_excel(uploaded_file, engine='xlrd')
                else:
                    st.error("❌ Unsupported file format.")
                    st.stop()
                    
                df_processed, ext_agency_df, civ_hierarchy, san_hierarchy = process_data(df_raw)
                main_categories = sorted(df_processed['MainCategory'].unique().tolist())
                
                valid_created_years = df_processed[COL_CREATED].dt.year.dropna().unique().tolist()
                valid_resolved_years = df_processed[COL_RESOLVED].dt.year.dropna().unique().tolist() if COL_RESOLVED in df_processed.columns else []
                all_years = sorted(list(set(valid_created_years + valid_resolved_years)), reverse=True)

                # ==========================================
                # 1. MAIN CATEGORY SUMMARY
                # ==========================================
                if st.session_state.current_view == "Main Category Summary":
                    st.subheader("📈 Main Category Summary")
                    summary_table = generate_pivot_summary(df_processed, 'MainCategory', "TOTAL")
                    
                    if not summary_table.empty:
                        body_df = summary_table.iloc[:-1]
                        total_series = summary_table.iloc[-1]
                        
                        st.markdown("##### 🎯 Individual Status Breakdown")
                        
                        # Dynamically generate metrics for every raw status
                        excluded_cols = ['Pending', 'Grand Total', '% Closure', 'Avg Closure Time (Days)']
                        status_cols = [c for c in summary_table.columns if c not in excluded_cols]
                        
                        if status_cols:
                            status_metrics = st.columns(len(status_cols))
                            for idx, s_col in enumerate(status_cols):
                                status_metrics[idx].metric(f"🔹 {s_col}", int(total_series[s_col]))
                        
                        st.markdown("<br>", unsafe_allow_html=True)
                        st.markdown("##### 🚜 Citywide Aggregates")
                        m1, m2, m3 = st.columns(3)
                        m1.metric("🚧 Total Pending", int(total_series['Pending']))
                        m2.metric("📋 Grand Total", int(total_series['Grand Total']))
                        m3.metric("✅ % Closure", f"{total_series['% Closure']:.2f}%")
                        
                        st.markdown("<br>", unsafe_allow_html=True)
                        st.markdown("##### 📂 Category-wise Breakdown")
                        st.dataframe(body_df, use_container_width=True, column_config={"% Closure": st.column_config.NumberColumn(format="%.2f%%")})
                    
                    st.markdown("---")
                    st.subheader("📊 Citywide & Zone-wise Snapshot")
                    c1, c2 = st.columns([2, 1])
                    
                    with c1:
                        st.markdown("**Tickets Raised vs. Closed by Zone**")
                        if COL_ZONE in df_processed.columns:
                            zone_raised = df_processed.groupby(COL_ZONE).size().rename("Total Raised")
                            zone_closed = df_processed[df_processed['StatusBucket'] == 'CLOSED'].groupby(COL_ZONE).size().rename("Total Closed")
                            zone_bar_df = pd.concat([zone_raised, zone_closed], axis=1).fillna(0).astype(int)
                            st.bar_chart(zone_bar_df, use_container_width=True)
                        else: st.info(f"⚠️ '{COL_ZONE}' column not found.")
                            
                    with c2:
                        st.markdown("**Citywide Status Breakdown**")
                        status_counts = df_processed['StatusBucket'].value_counts().reset_index()
                        status_counts.columns = ['Status', 'Count']
                        pie_chart = alt.Chart(status_counts).mark_arc(innerRadius=40).encode(
                            theta=alt.Theta(field="Count", type="quantitative"),
                            color=alt.Color(field="Status", type="nominal", scale=alt.Scale(domain=STATUS_COLUMNS, range=['#F59E0B', '#10B981'])),
                            tooltip=['Status', 'Count']
                        ).properties(height=350)
                        st.altair_chart(pie_chart, use_container_width=True)

                # ==========================================
                # 2. SUBCATEGORY DRILL-DOWN
                # ==========================================
                elif st.session_state.current_view == "Subcategory Drill-Down":
                    st.subheader("🔍 Subcategory Drill-Down")
                    
                    if not main_categories:
                        st.warning("⚠️ No valid main categories found.")
                    else:
                        st.markdown("##### 📅 View Settings")
                        c1, c2 = st.columns([1, 2])
                        with c1: use_date_sub = st.checkbox("Filter by Date Range", key="sub_date_check")
                        with c2:
                            if use_date_sub:
                                min_date = df_processed[COL_CREATED].min().date()
                                max_date = df_processed[COL_CREATED].max().date()
                                sub_dates = st.date_input("Select Date Range", value=(min_date, max_date), min_value=min_date, max_value=max_date, key="sub_dates")
                        
                        st.markdown("---")
                        
                        sub_view_df = df_processed.copy()
                        if use_date_sub and len(sub_dates) == 2:
                            start_d, end_d = sub_dates
                            sub_view_df = sub_view_df[(sub_view_df[COL_CREATED].dt.date >= start_d) & (sub_view_df[COL_CREATED].dt.date <= end_d)]
                            st.caption(f"Showing tickets from **{start_d.strftime('%d %b %Y')}** to **{end_d.strftime('%d %b %Y')}**")

                        tabs = st.tabs(main_categories)
                        for tab, main_cat in zip(tabs, main_categories):
                            with tab:
                                sub_df = sub_view_df[sub_view_df['MainCategory'] == main_cat]
                                if not sub_df.empty: display_with_fixed_footer(generate_pivot_summary(sub_df, 'Subcategory_Clean', f"{main_cat} Total"))
                                else: st.info(f"No tickets found for {main_cat} in this date range.")

                    st.markdown("---")
                    st.subheader("🔎 Ticket Inspector (Deep Dive)")
                    with st.expander("Click to Open Ticket Inspector", expanded=False):
                        f1, f2, f3 = st.columns(3)
                        with f1: filter_cat = st.selectbox("1. Select Main Category", ["All"] + main_categories)
                        with f2:
                            avail_subs = ["All"] + sorted(df_processed['Subcategory_Clean'].dropna().unique().tolist()) if filter_cat == "All" else ["All"] + sorted(df_processed[df_processed['MainCategory'] == filter_cat]['Subcategory_Clean'].dropna().unique().tolist())
                            filter_sub = st.selectbox("2. Select Subcategory", avail_subs)
                        with f3: filter_status = st.selectbox("3. Select Status", ["All"] + STATUS_COLUMNS)
                            
                        st.markdown("<br>", unsafe_allow_html=True)
                        d1, d2 = st.columns([1, 2])
                        with d1: use_date = st.checkbox("📅 Filter by Date Range")
                        with d2:
                            if use_date:
                                min_date, max_date = df_processed[COL_CREATED].min().date(), df_processed[COL_CREATED].max().date()
                                filter_dates = st.date_input("4. Select Date Range", value=(min_date, max_date), min_value=min_date, max_value=max_date)
                            
                        deep_dive_df = df_processed.copy()
                        if filter_cat != "All": deep_dive_df = deep_dive_df[deep_dive_df['MainCategory'] == filter_cat]
                        if filter_sub != "All": deep_dive_df = deep_dive_df[deep_dive_df['Subcategory_Clean'] == filter_sub]
                        if filter_status != "All": deep_dive_df = deep_dive_df[deep_dive_df['StatusBucket'] == filter_status]
                        if use_date and len(filter_dates) == 2:
                            start_d, end_d = filter_dates
                            deep_dive_df = deep_dive_df[(deep_dive_df[COL_CREATED].dt.date >= start_d) & (deep_dive_df[COL_CREATED].dt.date <= end_d)]
                            
                        st.markdown(f"**Found {len(deep_dive_df)} matching tickets:**")
                        
                        raw_cols = [COL_TICKET_ID, COL_ZONE, COL_WARD, COL_CREATED, 'AgeDays', COL_BEFORE_IMG, COL_AFTER_IMG]
                        display_cols = [c for c in raw_cols if c in deep_dive_df.columns]
                        out_df = deep_dive_df[display_cols].copy()
                        
                        out_df = out_df.rename(columns={
                            COL_TICKET_ID: "Ticket Number", COL_ZONE: "Zone", COL_WARD: "Ward", COL_CREATED: "Raised Date",
                            'AgeDays': "Age (Days)", COL_BEFORE_IMG: "Before Image Link", COL_AFTER_IMG: "After Image Link"
                        })
                        
                        st.dataframe(out_df, use_container_width=True, column_config={
                            "Before Image Link": st.column_config.ImageColumn("Before Image Preview"),
                            "After Image Link": st.column_config.ImageColumn("After Image Preview")
                        })

                # ==========================================
                # 3. ZONE-WISE DRILL DOWN
                # ==========================================
                elif st.session_state.current_view == "Zone-wise Drill-Down":
                    st.subheader("🗺️ Zone-wise Drill-Down")
                    if COL_ZONE not in df_processed.columns:
                        st.error(f"Column '{COL_ZONE}' required for this view is missing.")
                    else:
                        st.markdown("##### 📅 View Settings")
                        c1, c2 = st.columns([1, 2])
                        with c1: use_date_zone = st.checkbox("Filter by Date Range", key="zone_date_check")
                        with c2:
                            if use_date_zone:
                                min_date, max_date = df_processed[COL_CREATED].min().date(), df_processed[COL_CREATED].max().date()
                                zone_dates = st.date_input("Select Date Range", value=(min_date, max_date), min_value=min_date, max_value=max_date, key="zone_dates")
                        
                        st.markdown("---")
                        
                        zone_view_df = df_processed.copy()
                        if use_date_zone and len(zone_dates) == 2:
                            start_d, end_d = zone_dates
                            zone_view_df = zone_view_df[(zone_view_df[COL_CREATED].dt.date >= start_d) & (zone_view_df[COL_CREATED].dt.date <= end_d)]
                            st.caption(f"Showing tickets from **{start_d.strftime('%d %b %Y')}** to **{end_d.strftime('%d %b %Y')}**")

                        st.markdown("##### 📍 Zone Comparison by Status & Closure Time")
                        b3_cat_all = st.selectbox("Select Main Category (For Zone Comparison)", main_categories, key="b3_cat_all")
                        zone_matrix_df = zone_view_df[zone_view_df['MainCategory'] == b3_cat_all]
                        if not zone_matrix_df.empty: display_with_fixed_footer(generate_pivot_summary(zone_matrix_df, COL_ZONE, "ALL ZONES TOTAL", show_avg_time=True))
                        else: st.info("No tickets found for this combination.")
                        
                        st.markdown("<br>", unsafe_allow_html=True)
                        st.markdown("##### 📋 Subcategory Detail by Zone")
                        c1, c2 = st.columns(2)
                        with c1: b3_cat_spec = st.selectbox("Select Main Category", main_categories, key="b3_cat_spec")
                        with c2: b3_zone_spec = st.selectbox("Select Zone", sorted(df_processed[COL_ZONE].dropna().unique()), key="b3_zone_spec")
                        
                        zone_spec_df = zone_view_df[(zone_view_df['MainCategory'] == b3_cat_spec) & (zone_view_df[COL_ZONE] == b3_zone_spec)]
                        if not zone_spec_df.empty: display_with_fixed_footer(generate_pivot_summary(zone_spec_df, 'Subcategory_Clean', f"{b3_cat_spec} - {b3_zone_spec} Total", show_avg_time=True))
                        else: st.warning("No data found for this zone and category in the selected date range.")

                # ==========================================
                # 4. EXTERNAL AGENCIES (NEW FOR VARANASI)
                # ==========================================
                elif st.session_state.current_view == "External Agencies (NEW)":
                    st.subheader("🏢 External Agencies Performance")
                    st.caption("Tracking complaints assigned to departments outside the Municipal Corporation.")
                    if ext_agency_df.empty:
                        st.warning("Could not load external agency mappings from the Google Sheet.")
                    else:
                        sheet_officer_col = "Officer"
                        sheet_agency_col = "Agency"
                        
                        if sheet_officer_col not in ext_agency_df.columns or sheet_agency_col not in ext_agency_df.columns:
                            st.error(f"⚠️ Your Google Sheet must contain columns exactly named '{sheet_officer_col}' and '{sheet_agency_col}'. Current columns: {list(ext_agency_df.columns)}")
                        else:
                            # --- CLEANING & MERGING ---
                            df_processed['merge_helper'] = df_processed[COL_ASSIGNED].astype(str).str.lower().str.replace(r'[^a-z0-9]', '', regex=True)
                            ext_agency_df['merge_helper'] = ext_agency_df[sheet_officer_col].astype(str).str.lower().str.replace(r'[^a-z0-9]', '', regex=True)
                            
                            ext_data = pd.merge(df_processed, ext_agency_df, on='merge_helper', how='inner')
                            
                            if ext_data.empty:
                                st.info(f"No tickets found where '{COL_ASSIGNED}' matches the '{sheet_officer_col}' list.")
                            else:
                                # --- 1. OVERALL TABLE AGENCY FILTER ---
                                agencies = ["All"] + list(ext_data[sheet_agency_col].dropna().unique())
                                selected_agency = st.selectbox("🏢 Overall View: Filter by Agency", agencies)
                                
                                if selected_agency != "All":
                                    ext_data_filtered = ext_data[ext_data[sheet_agency_col] == selected_agency]
                                else:
                                    ext_data_filtered = ext_data.copy()
                                
                                st.markdown(f"**Total Tickets for Selected View:** {len(ext_data_filtered)}")
                                
                                # --- 2. OFFICER PERFORMANCE TABLE (ALL STATUSES) ---
                                st.markdown(f"##### 📊 Officer-wise Performance Breakdown")
                                
                                ext_counts = ext_data_filtered.groupby([sheet_officer_col, COL_STATUS]).size().unstack(fill_value=0)
                                
                                raw_statuses = list(ext_counts.columns)
                                closed_cols = [c for c in raw_statuses if str(c).strip().lower() in [x.lower() for x in VARANASI_CLOSED_FLAGS]]
                                pending_cols = [c for c in raw_statuses if c not in closed_cols]
                                
                                ext_counts['Pending'] = ext_counts[pending_cols].sum(axis=1) if pending_cols else 0
                                ext_counts['Grand Total'] = ext_counts[raw_statuses].sum(axis=1)
                                ext_counts['% Closure'] = ((ext_counts[closed_cols].sum(axis=1) if closed_cols else 0) / ext_counts['Grand Total'] * 100).fillna(0).round(2)
                                
                                cols_order = raw_statuses + ['Pending', 'Grand Total', '% Closure']
                                ext_counts = ext_counts[cols_order].sort_values(by='Pending', ascending=False)
                                
                                st.dataframe(ext_counts, use_container_width=True, column_config={"% Closure": st.column_config.NumberColumn(format="%.2f%%")})
                                
                                st.markdown("---")
                                
                                # --- 3. CASCADING OFFICER PENDENCY INSPECTOR ---
                                st.markdown(f"##### 🔎 Officer Pendency Inspector")
                                
                                # Setup Side-by-Side Dropdowns
                                c1, c2 = st.columns(2)
                                
                                with c1:
                                    insp_agencies = ["All Agencies"] + sorted(ext_data_filtered[sheet_agency_col].dropna().unique().tolist())
                                    insp_selected_agency = st.selectbox("1️⃣ Select Agency", insp_agencies, key="insp_agency")
                                    
                                with c2:
                                    # Dynamically filter Officer list based on the Agency selected in Box 1
                                    if insp_selected_agency != "All Agencies":
                                        avail_officers = sorted(ext_data_filtered[ext_data_filtered[sheet_agency_col] == insp_selected_agency][sheet_officer_col].dropna().unique().tolist())
                                    else:
                                        avail_officers = sorted(ext_data_filtered[sheet_officer_col].dropna().unique().tolist())
                                        
                                    selected_officer = st.selectbox("2️⃣ Select Officer", ["Select an Officer..."] + avail_officers, key="insp_officer")
                                
                                if selected_officer != "Select an Officer...":
                                    # Filter tickets for this officer that are PENDING
                                    pendency_data = ext_data_filtered[(ext_data_filtered[sheet_officer_col] == selected_officer) & (ext_data_filtered['StatusBucket'] == 'PENDING')].copy()
                                    
                                    if pendency_data.empty:
                                        st.success(f"🎉 No pending tickets found for {selected_officer}!")
                                    else:
                                        st.markdown(f"**Found {len(pendency_data)} pending tickets for {selected_officer}:**")
                                        
                                        # Construct Google Maps Link
                                        col_lat = "Latitude" if "Latitude" in pendency_data.columns else ("Lat" if "Lat" in pendency_data.columns else None)
                                        col_lon = "Longitude" if "Longitude" in pendency_data.columns else ("Long" if "Long" in pendency_data.columns else None)
                                        
                                        if col_lat and col_lon:
                                            pendency_data['Google Map Link'] = pendency_data.apply(
                                                lambda r: f"https://maps.google.com/?q={r[col_lat]},{r[col_lon]}" if pd.notna(r[col_lat]) and pd.notna(r[col_lon]) else None, axis=1
                                            )
                                        else:
                                            pendency_data['Google Map Link'] = None
                                            
                                        # Prepare columns for display
                                        display_cols = [COL_TICKET_ID, COL_CREATED, 'Subcategory_Clean', 'AgeDays', COL_ZONE, COL_WARD, 'Google Map Link', COL_BEFORE_IMG, COL_AFTER_IMG]
                                        final_cols = [c for c in display_cols if c in pendency_data.columns]
                                        
                                        out_df = pendency_data[final_cols].copy()
                                        
                                        # Rename to user-friendly headers
                                        out_df = out_df.rename(columns={
                                            COL_TICKET_ID: "Ticket Number", 
                                            COL_CREATED: "Created Date", 
                                            'Subcategory_Clean': "Subcategory",
                                            'AgeDays': "Age (Days)", 
                                            COL_ZONE: "Zone", 
                                            COL_WARD: "Ward", 
                                            COL_BEFORE_IMG: "Before Photo", 
                                            COL_AFTER_IMG: "After Photo"
                                        })
                                        
                                        # Display the table with native Streamlit column formatting
                                        st.dataframe(
                                            out_df, 
                                            use_container_width=True,
                                            column_config={
                                                "Before Photo": st.column_config.ImageColumn("Before Photo"),
                                                "After Photo": st.column_config.ImageColumn("After Photo"),
                                                "Created Date": st.column_config.DatetimeColumn("Created Date", format="DD MMM YYYY, HH:mm"),
                                                "Google Map Link": st.column_config.LinkColumn("Google Map Link", display_text="📍 View on Map")
                                            }
                                        )

                # ==========================================
                # 5. OFFICER LEADERBOARD (HIERARCHY VIEW)
                # ==========================================
                elif st.session_state.current_view == "Officer Leaderboard":
                    st.subheader("🏆 Internal Hierarchy Pendency Tracking")
                    st.caption("Tickets fuzzy-mapped by Location (Zone + Ward) directly to Supervisor and JE / SFI")
                    
                    unresolved_df = df_processed[df_processed['StatusBucket'].isin(UNRESOLVED_STATUSES)].copy()
                    
                    # --- UPGRADED DEBUG TOOL ---
                    unmapped_df = unresolved_df[unresolved_df['Reporting_L1'].str.contains('Unassigned', na=False)]
                    if not unmapped_df.empty:
                        st.error(f"⚠️ **{len(unmapped_df)} unresolved tickets** could not be mapped to ANY internal SFI/JE based on their Location.")
                        
                        with st.expander("🛠️ Debug: Why are these tickets Unassigned?"):
                            st.markdown("Python is using **Fuzzy Matching**. It checks if the Zone matches, and if the Google Sheet Ward is *contained* within the Data Dump Ward. Here is how the raw data looks after being cleaned:")
                            
                            sample_fails = unmapped_df[[COL_TICKET_ID, COL_ZONE, COL_WARD]].drop_duplicates().head(10)
                            sample_fails['Zone (Dump Cleaned)'] = sample_fails[COL_ZONE].apply(location_clean)
                            sample_fails['Ward (Dump Cleaned)'] = sample_fails[COL_WARD].apply(location_clean)
                            st.dataframe(sample_fails, use_container_width=True)
                            
                            st.markdown("**Keys Python successfully loaded from Google Sheets (First 15):**")
                            c1, c2 = st.columns(2)
                            c1.markdown("**Engineering Location Keys:**")
                            c1.write([f"Zone: {m['zone']} | Ward: {m['ward']}" for m in civ_hierarchy][:15])
                            c2.markdown("**Sanitation Location Keys:**")
                            c2.write([f"Zone: {m['zone']} | Ward: {m['ward']}" for m in san_hierarchy][:15])
                            
                        csv = unmapped_df.to_csv(index=False).encode('utf-8')
                        st.download_button(label="⬇️ Download Unmapped Tickets (CSV)", data=csv, file_name=f"unmapped_tickets.csv", mime="text/csv", type="secondary")
                    
                    sanitation_df = unresolved_df[unresolved_df['MainCategory'] == 'Sanitation']
                    eng_df = unresolved_df[unresolved_df['MainCategory'] != 'Sanitation'] 
                    
                    t1, t2 = st.tabs(["🧹 Sanitation Department (SFIs & Supervisors)", "🏗️ Engineering Department (JEs & Supervisors)"])
                    
                    def draw_hierarchy_leaderboards(df_dept, l1_title):
                        # Filter out unassigned
                        clean_df = df_dept[~df_dept['Reporting_L1'].str.contains('Unassigned', na=False)].copy()
                        if clean_df.empty:
                            st.info(f"No unresolved tickets found mapped to {l1_title}s.")
                            return
                            
                        # --- Level 1: JE / SFI Pendency (Top Level Sum) ---
                        st.markdown(f"#### 🥇 {l1_title} Pendency (Sum of all their Supervisors)")
                        l1_counts = clean_df.groupby('Reporting_L1').size().reset_index(name='Pending Tickets')
                        l1_counts = l1_counts.sort_values('Pending Tickets', ascending=False).reset_index(drop=True)
                        l1_counts.columns = [f"{l1_title} Name", 'Pending Tickets']
                        l1_counts.index = l1_counts.index + 1
                        st.dataframe(l1_counts, use_container_width=True)
                        
                        st.markdown("<br>", unsafe_allow_html=True)
                        
                        # --- Level 2: Supervisor Pendency ---
                        st.markdown(f"#### 👥 Supervisor Pendency (Field Level)")
                        
                        # Add a filter to drill down by SFI/JE
                        l1_list = ["All"] + sorted(clean_df['Reporting_L1'].dropna().unique().tolist())
                        selected_l1 = st.selectbox(f"Filter Supervisors by specific {l1_title}:", l1_list, key=f"filter_{l1_title}")
                        
                        if selected_l1 != "All":
                            sup_df = clean_df[clean_df['Reporting_L1'] == selected_l1]
                        else:
                            sup_df = clean_df
                            
                        sup_counts = sup_df.groupby(['Reporting_L1', 'Reporting_Supervisor']).size().reset_index(name='Pending Tickets')
                        sup_counts = sup_counts.sort_values('Pending Tickets', ascending=False).reset_index(drop=True)
                        sup_counts.columns = [f"Reports to ({l1_title})", "Supervisor Name", 'Pending Tickets']
                        sup_counts.index = sup_counts.index + 1
                        st.dataframe(sup_counts, use_container_width=True)

                    with t1: draw_hierarchy_leaderboards(sanitation_df, "SFI")
                    with t2: draw_hierarchy_leaderboards(eng_df, "JE")


                # ==========================================
                # 6. Age-wise Pendency
                # ==========================================
                elif st.session_state.current_view == "Age-wise Pendency":
                    st.subheader("⏳ Age-wise Pendency Analysis")
                    b5_cat = st.selectbox("Select Category", ["All Categories"] + main_categories)
                    
                    if b5_cat != "All Categories":
                        age_df = df_processed[(df_processed['MainCategory'] == b5_cat) & (df_processed['StatusBucket'].isin(UNRESOLVED_STATUSES))]
                        grouping_col = 'Subcategory_Clean'
                    else:
                        age_df = df_processed[df_processed['StatusBucket'].isin(UNRESOLVED_STATUSES)]
                        grouping_col = 'MainCategory'
                        
                    if not age_df.empty:
                        st.markdown("##### 📊 Age-wise Summary")
                        st.dataframe(generate_aging_summary(age_df, grouping_col), use_container_width=True)
                    else: st.success("No unresolved tickets found for this category.")
                        
                    st.markdown("---")
                    st.subheader("🔎 Pendency Ticket Inspector")
                    with st.expander("Click to Open Pendency Inspector", expanded=False):
                        f1, f2, f3 = st.columns(3)
                        with f1: filter_cat_age = st.selectbox("1. Category", ["All"] + main_categories, key="insp_cat_age")
                        with f2:
                            avail_subs_age = ["All"] + sorted(df_processed['Subcategory_Clean'].dropna().unique().tolist()) if filter_cat_age == "All" else ["All"] + sorted(df_processed[df_processed['MainCategory'] == filter_cat_age]['Subcategory_Clean'].dropna().unique().tolist())
                            filter_sub_age = st.selectbox("2. Subcategory", avail_subs_age, key="insp_sub_age")
                        with f3: filter_age_bucket = st.selectbox("3. Age Bucket", ["All", '< 1 Month', '1-6 Months', '6-12 Months', '> 1 Year'])
                            
                        insp_age_df = df_processed[df_processed['StatusBucket'].isin(UNRESOLVED_STATUSES)].copy()
                        if filter_cat_age != "All": insp_age_df = insp_age_df[insp_age_df['MainCategory'] == filter_cat_age]
                        if filter_sub_age != "All": insp_age_df = insp_age_df[insp_age_df['Subcategory_Clean'] == filter_sub_age]
                        if filter_age_bucket != "All": insp_age_df = insp_age_df[insp_age_df['AgeBucket'] == filter_age_bucket]
                            
                        st.markdown(f"**Found {len(insp_age_df)} pending tickets:**")
                        
                        col_lat = "Latitude" if "Latitude" in insp_age_df.columns else ("Lat" if "Lat" in insp_age_df.columns else None)
                        col_lon = "Longitude" if "Longitude" in insp_age_df.columns else ("Long" if "Long" in insp_age_df.columns else None)
                        
                        if col_lat and col_lon:
                            insp_age_df['Location'] = insp_age_df.apply(
                                lambda r: f"https://maps.google.com/?q={r[col_lat]},{r[col_lon]}" if pd.notna(r[col_lat]) and pd.notna(r[col_lon]) else None, axis=1
                            )
                        else:
                            insp_age_df['Location'] = None

                        raw_cols_age = [COL_TICKET_ID, COL_CREATED, COL_ZONE, COL_WARD, 'Location', COL_BEFORE_IMG]
                        display_cols_age = [c for c in raw_cols_age if c in insp_age_df.columns]
                        
                        out_age_df = insp_age_df[display_cols_age].copy()
                        out_age_df = out_age_df.rename(columns={
                            COL_TICKET_ID: "Ticket Number", COL_CREATED: "Raised Date", COL_ZONE: "Zone", COL_WARD: "Ward", COL_BEFORE_IMG: "Before Image"
                        })
                        
                        st.dataframe(
                            out_age_df, 
                            use_container_width=True,
                            column_config={
                                "Before Image": st.column_config.ImageColumn("Before Image"),
                                "Raised Date": st.column_config.DatetimeColumn("Raised Date", format="DD MMM YYYY, HH:mm"),
                                "Location": st.column_config.LinkColumn("Location", display_text="📍 View Map")
                            }
                        )
                        
                        # --- EXCEL DOWNLOAD BUTTON FOR FIELD VERIFICATION ---
                        st.markdown("<br>", unsafe_allow_html=True)
                        
                        buffer = io.BytesIO()
                        with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
                            out_age_df.to_excel(writer, index=False, sheet_name='Pending_Tickets')
                            worksheet = writer.sheets['Pending_Tickets']
                            for idx, col in enumerate(out_age_df.columns):
                                series = out_age_df[col]
                                max_len = max((series.apply(lambda x: len(str(x))).max(), len(str(series.name)))) + 2
                                worksheet.column_dimensions[chr(65 + idx)].width = min(max_len, 50) 
                                
                        excel_data = buffer.getvalue()
                        st.download_button(label="⬇️ Download Pending List for Field Team (Excel)", data=excel_data, file_name=f"pendency_field_report.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")

                # ==========================================
                # 7. MONTHLY TREND ANALYSIS
                # ==========================================
                elif st.session_state.current_view == "Monthly Trend Analysis":
                    st.subheader("📅 Monthly Trend Analysis")
                    if all_years:
                        selected_year = st.selectbox("Select Year", all_years, key="trend_year")
                        st.markdown(f"**1. Monthly Ticket Volume ({selected_year})**")
                        
                        raised_mask = df_processed[COL_CREATED].dt.year == selected_year
                        raised_counts = df_processed[raised_mask][COL_CREATED].dt.month.value_counts().rename("Tickets Raised")
                        
                        closed_counts = pd.Series(dtype=int, name="Tickets Closed")
                        if COL_RESOLVED in df_processed.columns:
                            closed_mask = (df_processed[COL_RESOLVED].dt.year == selected_year) & (df_processed['StatusBucket'] == 'CLOSED')
                            closed_counts = df_processed[closed_mask][COL_RESOLVED].dt.month.value_counts().rename("Tickets Closed")
                        
                        trend_df = pd.concat([raised_counts, closed_counts], axis=1).fillna(0).astype(int)
                        if not trend_df.empty:
                            trend_df = trend_df.sort_index()
                            table_df = trend_df.copy()
                            table_df.index = table_df.index.map(lambda x: calendar.month_abbr[int(x)] if pd.notna(x) else 'Unknown')
                            table_df.index.name = "Month"
                            
                            total_row = pd.DataFrame([{'Tickets Raised': table_df['Tickets Raised'].sum(), 'Tickets Closed': table_df['Tickets Closed'].sum()}], index=['**TOTAL**'])
                            st.dataframe(pd.concat([table_df, total_row]), use_container_width=True)
                            
                            chart_df = trend_df.copy()
                            chart_df.index = [f"{selected_year}-{str(int(m)).zfill(2)}" for m in chart_df.index]
                            st.bar_chart(chart_df, use_container_width=True)
                            
                            st.markdown("---")
                            st.markdown(f"**2. Average Closure Days by Subcategory ({selected_year})**")
                            
                            if COL_RESOLVED in df_processed.columns:
                                closed_year_df = df_processed[(df_processed[COL_RESOLVED].dt.year == selected_year) & (df_processed['StatusBucket'] == 'CLOSED')].copy()
                                if not closed_year_df.empty and 'ClosureTimeDays' in closed_year_df.columns:
                                    closed_year_df['ResolvedMonth'] = closed_year_df[COL_RESOLVED].dt.month
                                    
                                    st.markdown("##### 🏢 Main Category Averages")
                                    main_avg_pivot = closed_year_df.groupby(['MainCategory', 'ResolvedMonth'])['ClosureTimeDays'].mean().unstack(fill_value=None).round(1)
                                    for m in range(1, 13):
                                        if m not in main_avg_pivot.columns: main_avg_pivot[m] = None
                                    main_avg_pivot = main_avg_pivot[range(1, 13)]
                                    main_avg_pivot.columns = [calendar.month_abbr[m] for m in range(1, 13)]
                                    main_avg_pivot['Yearly Avg'] = closed_year_df.groupby('MainCategory')['ClosureTimeDays'].mean().round(1)
                                    
                                    monthly_avgs = closed_year_df.groupby('ResolvedMonth')['ClosureTimeDays'].mean().round(1)
                                    total_row_data = {calendar.month_abbr[m]: monthly_avgs.get(m, None) for m in range(1, 13)}
                                    total_row_data['Yearly Avg'] = closed_year_df['ClosureTimeDays'].mean().round(1)
                                    st.dataframe(pd.concat([main_avg_pivot, pd.DataFrame([total_row_data], index=['**OVERALL AVG**'])]), use_container_width=True)
                                    
                                    st.markdown("##### 🔍 Subcategory Drill-Down")
                                    for main_cat in sorted(closed_year_df['MainCategory'].unique()):
                                        with st.expander(f"📂 {main_cat} Subcategories"):
                                            sub_df = closed_year_df[closed_year_df['MainCategory'] == main_cat]
                                            sub_pivot = sub_df.groupby(['Subcategory_Clean', 'ResolvedMonth'])['ClosureTimeDays'].mean().unstack(fill_value=None).round(1)
                                            for m in range(1, 13):
                                                if m not in sub_pivot.columns: sub_pivot[m] = None
                                            sub_pivot = sub_pivot[range(1, 13)]
                                            sub_pivot.columns = [calendar.month_abbr[m] for m in range(1, 13)]
                                            sub_pivot['Yearly Avg'] = sub_df.groupby('Subcategory_Clean')['ClosureTimeDays'].mean().round(1)
                                            st.dataframe(sub_pivot, use_container_width=True)
                                            
                                    st.markdown("---")
                                    st.markdown("**3. Category-wise Average Closure Trend**")
                                    line_df = closed_year_df.groupby(['ResolvedMonth', 'MainCategory'])['ClosureTimeDays'].mean().unstack()
                                    line_df.index = [f"{selected_year}-{str(int(m)).zfill(2)}" for m in line_df.index]
                                    st.line_chart(line_df, use_container_width=True)
                                else: st.info("No closure time data available.")
                    else: st.warning("⚠️ No valid dates found in the data.")

                # ==========================================
                # 8. CUSTOM DATE RANGE
                # ==========================================
                elif st.session_state.current_view == "Custom Date Range Analysis":
                    st.subheader("📆 Custom Date Range Analysis")
                    c1, c2 = st.columns(2)
                    with c1:
                        min_date, max_date = df_processed[COL_CREATED].min().date(), df_processed[COL_CREATED].max().date()
                        custom_dates = st.date_input("1️⃣ Select Date Range", value=(min_date, max_date), min_value=min_date, max_value=max_date)
                    with c2: custom_cat = st.selectbox("2️⃣ Select Category", ["All Categories"] + main_categories)
                        
                    if len(custom_dates) == 2:
                        start_date, end_date = custom_dates
                        raised_mask = (df_processed[COL_CREATED].dt.date >= start_date) & (df_processed[COL_CREATED].dt.date <= end_date)
                        raised_df = df_processed[raised_mask]
                        
                        if COL_RESOLVED in df_processed.columns:
                            closed_mask = (df_processed[COL_RESOLVED].dt.date >= start_date) & (df_processed[COL_RESOLVED].dt.date <= end_date) & (df_processed['StatusBucket'] == 'CLOSED')
                            closed_df = df_processed[closed_mask]
                            closed_out_of_raised_df = raised_df[(raised_df['StatusBucket'] == 'CLOSED') & (raised_df[COL_RESOLVED].dt.date >= start_date) & (raised_df[COL_RESOLVED].dt.date <= end_date)]
                        else:
                            closed_df = closed_out_of_raised_df = pd.DataFrame(columns=df_processed.columns)
                            
                        if custom_cat != "All Categories":
                            raised_df = raised_df[raised_df['MainCategory'] == custom_cat]
                            closed_df = closed_df[closed_df['MainCategory'] == custom_cat]
                            closed_out_of_raised_df = closed_out_of_raised_df[closed_out_of_raised_df['MainCategory'] == custom_cat]
                            group_col = 'Subcategory_Clean'
                        else: group_col = 'MainCategory'
                            
                        raised_grouped = raised_df.groupby(group_col).size().rename("Total Raised")
                        closed_grouped = closed_df.groupby(group_col).size().rename("Total Closed")
                        closed_out_grouped = closed_out_of_raised_df.groupby(group_col).size().rename("Closed (Out of Raised)")
                        
                        custom_summary = pd.concat([raised_grouped, closed_grouped, closed_out_grouped], axis=1).fillna(0).astype(int)
                        if not custom_summary.empty:
                            custom_summary["% of New Tickets Resolved"] = ((custom_summary["Closed (Out of Raised)"] / custom_summary["Total Raised"]) * 100).fillna(0).round(2)
                            total_raised = custom_summary["Total Raised"].sum()
                            total_row = pd.DataFrame([{
                                "Total Raised": total_raised, "Total Closed": custom_summary["Total Closed"].sum(),
                                "Closed (Out of Raised)": custom_summary["Closed (Out of Raised)"].sum(), 
                                "% of New Tickets Resolved": round((custom_summary["Closed (Out of Raised)"].sum() / total_raised * 100), 2) if total_raised > 0 else 0
                            }], index=["**TOTAL**"])
                            
                            st.dataframe(pd.concat([custom_summary, total_row]), use_container_width=True, column_config={"% of New Tickets Resolved": st.column_config.NumberColumn(format="%.2f%%")})
                            st.bar_chart(custom_summary[["Total Raised", "Total Closed", "Closed (Out of Raised)"]], use_container_width=True)
                        else: st.info("No data found for this specific combination.")

                # ==========================================
                # 9. QUARTERLY PERFORMANCE (FY)
                # ==========================================
                elif st.session_state.current_view == "Quarterly Performance (FY)":
                    st.subheader("📊 Quarterly Performance (FY)")
                    def get_fy(date_val):
                        if pd.isna(date_val): return None
                        if date_val.month <= 3: return f"{date_val.year - 1}-{str(date_val.year)[-2:]}"
                        else: return f"{date_val.year}-{str(date_val.year + 1)[-2:]}"
                    
                    def get_fy_q(date_val):
                        if pd.isna(date_val): return None
                        if date_val.month in [4, 5, 6]: return "Q1 (Apr-Jun)"
                        elif date_val.month in [7, 8, 9]: return "Q2 (Jul-Sep)"
                        elif date_val.month in [10, 11, 12]: return "Q3 (Oct-Dec)"
                        else: return "Q4 (Jan-Mar)"

                    fy_df = df_processed.copy()
                    fy_df['FY'] = fy_df[COL_CREATED].apply(get_fy)
                    fy_df['FY_Quarter'] = fy_df[COL_CREATED].apply(get_fy_q)

                    if COL_RESOLVED in fy_df.columns:
                        fy_df['Resolved_FY'] = fy_df[COL_RESOLVED].apply(get_fy)
                        fy_df['Resolved_FY_Quarter'] = fy_df[COL_RESOLVED].apply(get_fy_q)

                    available_fys = sorted(fy_df['FY'].dropna().unique().tolist(), reverse=True)
                    
                    if available_fys:
                        c1, c2 = st.columns(2)
                        with c1: selected_fy = st.selectbox("1️⃣ Select Financial Year", available_fys)
                        with c2: quarterly_cat = st.selectbox("2️⃣ Select Category", ["All Categories"] + main_categories)
                        
                        q_base_df = fy_df[fy_df['FY'] == selected_fy].copy()
                        q_closed_base_df = fy_df[fy_df['Resolved_FY'] == selected_fy].copy() if COL_RESOLVED in fy_df.columns else pd.DataFrame(columns=fy_df.columns)

                        if quarterly_cat != "All Categories":
                            q_base_df = q_base_df[q_base_df['MainCategory'] == quarterly_cat]
                            q_closed_base_df = q_closed_base_df[q_closed_base_df['MainCategory'] == quarterly_cat]
                        
                        if not q_base_df.empty or not q_closed_base_df.empty:
                            q_raised = q_base_df.groupby('FY_Quarter').size().rename("Tickets Raised")
                            q_total_closed = q_closed_base_df[q_closed_base_df['StatusBucket'] == 'CLOSED'].groupby('Resolved_FY_Quarter').size().rename("Total Closed")
                            
                            if COL_RESOLVED in q_base_df.columns:
                                same_q_mask = (q_base_df['StatusBucket'] == 'CLOSED') & (q_base_df['Resolved_FY_Quarter'] == q_base_df['FY_Quarter']) & (q_base_df['Resolved_FY'] == q_base_df['FY'])
                                q_resolved = q_base_df[same_q_mask].groupby('FY_Quarter').size().rename("Resolved Same Quarter")
                            else: q_resolved = pd.Series(dtype=int, name="Resolved Same Quarter")
                            
                            quarter_summary = pd.concat([q_raised, q_total_closed, q_resolved], axis=1).fillna(0).astype(int)
                            for q in ['Q1 (Apr-Jun)', 'Q2 (Jul-Sep)', 'Q3 (Oct-Dec)', 'Q4 (Jan-Mar)']:
                                if q not in quarter_summary.index: quarter_summary.loc[q] = [0, 0, 0]
                            
                            quarter_summary = quarter_summary.sort_index()
                            quarter_summary['% Resolved Same Quarter'] = ((quarter_summary['Resolved Same Quarter'] / quarter_summary['Tickets Raised']) * 100).fillna(0).round(2)
                            total_raised = quarter_summary["Tickets Raised"].sum()
                            total_row = pd.DataFrame([{
                                "Tickets Raised": total_raised, "Total Closed": quarter_summary["Total Closed"].sum(),
                                "Resolved Same Quarter": quarter_summary["Resolved Same Quarter"].sum(), 
                                "% Resolved Same Quarter": round((quarter_summary["Resolved Same Quarter"].sum() / total_raised * 100), 2) if total_raised > 0 else 0
                            }], index=["**TOTAL**"])
                            
                            st.dataframe(quarter_summary, use_container_width=True, column_config={"% Resolved Same Quarter": st.column_config.NumberColumn(format="%.2f%%")})
                            st.bar_chart(quarter_summary[['Tickets Raised', 'Total Closed', 'Resolved Same Quarter']], use_container_width=True)
                            
                        st.markdown("---")
                        st.markdown("##### 🚜 Category Gap Analysis Trend")
                        c3, c4 = st.columns(2)
                        with c3: gap_fy = st.selectbox("3️⃣ Select Financial Year (Gap Trend)", available_fys, key="gap_fy")
                        with c4: gap_cats = st.multiselect("4️⃣ Select Categories", options=main_categories, default=main_categories[:2] if len(main_categories) >=2 else main_categories)
                        
                        if gap_cats:
                            sm_df = fy_df[(fy_df['FY'] == gap_fy) & (fy_df['MainCategory'].isin(gap_cats))].copy()
                            if not sm_df.empty:
                                sm_raised = sm_df.groupby('FY_Quarter').size().rename("Tickets Raised")
                                if COL_RESOLVED in sm_df.columns:
                                    sm_closed = sm_df[(sm_df['StatusBucket'] == 'CLOSED') & (sm_df['Resolved_FY_Quarter'] == sm_df['FY_Quarter']) & (sm_df['Resolved_FY'] == sm_df['FY'])].groupby('FY_Quarter').size().rename("Closed Same Quarter")
                                else: sm_closed = pd.Series(dtype=int, name="Closed Same Quarter")
                                    
                                sm_trend = pd.concat([sm_raised, sm_closed], axis=1).fillna(0).astype(int)
                                for q in ['Q1 (Apr-Jun)', 'Q2 (Jul-Sep)', 'Q3 (Oct-Dec)', 'Q4 (Jan-Mar)']:
                                    if q not in sm_trend.index: sm_trend.loc[q] = [0, 0]
                                
                                sm_trend = sm_trend.sort_index()
                                sm_trend['Gap (Unresolved)'] = sm_trend['Tickets Raised'] - sm_trend['Closed Same Quarter']
                                sm_trend['% Resolved Same Quarter'] = ((sm_trend['Closed Same Quarter'] / sm_trend['Tickets Raised']) * 100).fillna(0).round(2)
                                
                                st.dataframe(sm_trend, use_container_width=True, column_config={"% Resolved Same Quarter": st.column_config.NumberColumn(format="%.2f%%")})
                                st.line_chart(sm_trend[['Tickets Raised', 'Closed Same Quarter']], use_container_width=True)

                # ==========================================
                # 10. SURVEYOR PERFORMANCE
                # ==========================================
                elif st.session_state.current_view == "Surveyor Performance":
                    st.subheader("📝 Surveyor Performance & Operations")
                    
                    if COL_SURVEYOR in df_processed.columns:
                        view_df = df_processed.copy()
                            
                        st.markdown("### 🏆 Top Surveyors Overview")
                        if all_years:
                            surveyor_year = st.selectbox("Select Year for Overview", all_years, key="surv_year")
                            surveyor_df = view_df[view_df[COL_CREATED].dt.year == surveyor_year]
                            if not surveyor_df.empty:
                                user_ticket_counts = surveyor_df[COL_SURVEYOR].value_counts()
                                top_users = user_ticket_counts[user_ticket_counts >= 100].index.tolist()
                                if top_users:
                                    top_surveyor_df = surveyor_df[surveyor_df[COL_SURVEYOR].isin(top_users)]
                                    surveyor_pivot = pd.crosstab(index=top_surveyor_df[COL_CREATED].dt.month, columns=top_surveyor_df[COL_SURVEYOR], margins=True, margins_name='**TOTAL**')
                                    surveyor_pivot.index = surveyor_pivot.index.map(lambda val: calendar.month_abbr[int(val)] if str(val).isdigit() or isinstance(val, (int, float)) else val)
                                    surveyor_pivot.index.name = "Month"
                                    st.dataframe(surveyor_pivot, use_container_width=True)
                                else: st.info(f"No authorized surveyor raised 100+ tickets in {surveyor_year}.")
                        
                        st.markdown("---")
                        st.markdown("### 🔍 Surveyor Deep Dive & Inspector")
                        c1, c2 = st.columns(2)
                        with c1:
                            min_date, max_date = view_df[COL_CREATED].min().date(), view_df[COL_CREATED].max().date()
                            surv_dates = st.date_input("1. Select Date Range", value=(min_date, max_date), min_value=min_date, max_value=max_date, key="surv_dates")
                        with c2:
                            all_surveyors = sorted(view_df[COL_SURVEYOR].dropna().unique().tolist())
                            selected_surv = st.selectbox("2. Select Surveyor", ["Select a Surveyor..."] + all_surveyors)
                            
                        if len(surv_dates) == 2 and selected_surv != "Select a Surveyor...":
                            start_d, end_d = surv_dates
                            mask = ((view_df[COL_CREATED].dt.date >= start_d) & (view_df[COL_CREATED].dt.date <= end_d) & (view_df[COL_SURVEYOR] == selected_surv))
                            surv_filtered_df = view_df[mask].copy()
                            
                            if not surv_filtered_df.empty:
                                st.markdown(f"**Category-wise Tickets for {selected_surv}**")
                                cat_counts = surv_filtered_df['MainCategory'].value_counts().reset_index()
                                cat_counts.columns = ['Category', 'Tickets Raised']
                                cat_counts.index = cat_counts.index + 1
                                st.dataframe(cat_counts, use_container_width=True)
                                
                                st.markdown(f"**Detailed Tickets ({len(surv_filtered_df)} found)**")
                                raw_cols = [COL_TICKET_ID, COL_CREATED, COL_STATUS, COL_WARD, COL_ZONE, COL_BEFORE_IMG, COL_AFTER_IMG]
                                display_cols = [c for c in raw_cols if c in surv_filtered_df.columns]
                                out_df = surv_filtered_df[display_cols].copy()
                                out_df = out_df.rename(columns={COL_TICKET_ID: "Ticket Number", COL_CREATED: "Raised Date", COL_STATUS: "Status", COL_WARD: "Ward", COL_ZONE: "Zone", COL_BEFORE_IMG: "Before Image", COL_AFTER_IMG: "After Image"})
                                st.dataframe(out_df, use_container_width=True, column_config={"Before Image": st.column_config.ImageColumn("Before Image"), "After Image": st.column_config.ImageColumn("After Image"), "Raised Date": st.column_config.DatetimeColumn("Raised Date", format="DD MMM YYYY, HH:mm")})
                            else: st.info("No tickets found for this surveyor in the selected date range.")
                                
                        st.markdown("---")
                        st.markdown("### 📅 Ward Survey Schedule")
                        st.caption("Tracks the last ticket raised by an authorized surveyor in each ward and projects the next 30-day survey deadline.")
                        
                        if COL_ZONE in view_df.columns:
                            schedule_zone = st.selectbox("Select Zone for Schedule", ["All"] + sorted(view_df[COL_ZONE].dropna().unique().tolist()))
                            sched_df = view_df[view_df[COL_ZONE] == schedule_zone] if schedule_zone != "All" else view_df.copy()
                        else: sched_df = view_df.copy()
                            
                        if not sched_df.empty and COL_WARD in sched_df.columns:
                            schedule_summary = sched_df.groupby(COL_WARD)[COL_CREATED].max().reset_index()
                            schedule_summary.columns = ['Ward', 'Last Survey Date']
                            schedule_summary['Next Survey Due Date'] = schedule_summary['Last Survey Date'] + pd.Timedelta(days=30)
                            schedule_summary = schedule_summary.sort_values('Next Survey Due Date', ascending=True).reset_index(drop=True)
                            schedule_summary.index = schedule_summary.index + 1
                            st.dataframe(schedule_summary, use_container_width=True, column_config={"Last Survey Date": st.column_config.DateColumn("Last Survey Date", format="DD MMM YYYY"), "Next Survey Due Date": st.column_config.DateColumn("Next Survey Due Date", format="DD MMM YYYY")})
                        else: st.warning("No Ward data available for the schedule.")
                    else: st.warning(f"⚠️ Column '{COL_SURVEYOR}' not found.")

        except Exception as e:
            st.error(f"❌ Error: {str(e)}")
            st.exception(e)
    else: st.info("👆 Please upload the Varanasi CSV Data Dump in the sidebar to begin.")

if __name__ == "__main__":
    main()
